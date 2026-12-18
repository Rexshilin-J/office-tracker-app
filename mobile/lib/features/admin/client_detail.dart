import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../shared/ui.dart';
import 'lead_common.dart';

const _muted = Color(0xFF718096);

/// Client details: contact info, projects and the leads that became this client.
class ClientDetailScreen extends StatefulWidget {
  final int clientId;
  const ClientDetailScreen({super.key, required this.clientId});

  @override
  State<ClientDetailScreen> createState() => _ClientDetailScreenState();
}

class _ClientDetailScreenState extends State<ClientDetailScreen> {
  Map<String, dynamic>? client;
  List<Map<String, dynamic>> projects = [];
  List<Map<String, dynamic>> leads = [];
  List<Map<String, dynamic>> logins = [];
  String? error;

  /// Only a Super Admin manages client logins (the server enforces it too).
  bool get _canManageLogins => Api.instance.role == 'SUPER_ADMIN';

  @override
  void initState() {
    super.initState();
    _load();
  }

  /// A list the current role may not be allowed to see simply comes back empty.
  Future<List<Map<String, dynamic>>> _optionalList(
      String path, Map<String, String>? query) async {
    try {
      return asMapList(await Api.instance.get(path, query: query));
    } on ApiException {
      return <Map<String, dynamic>>[];
    }
  }

  Future<void> _load() async {
    try {
      // All requests at once (they used to run one after the other).
      final r = await Future.wait<dynamic>([
        Api.instance.get('/api/clients/${widget.clientId}/'),
        Api.instance
            .get('/api/projects/', query: {'client': '${widget.clientId}'}),
        _optionalList('/api/leads/', {'client': '${widget.clientId}'}),
        _canManageLogins
            ? _optionalList('/api/clients/${widget.clientId}/logins/', null)
            : Future.value(<Map<String, dynamic>>[]),
      ]);
      if (!mounted) return;
      setState(() {
        client = asMap(r[0]);
        projects = asMapList(r[1])
            .where((p) => p['client'] == widget.clientId)
            .toList();
        leads = r[2] as List<Map<String, dynamic>>;
        logins = r[3] as List<Map<String, dynamic>>;
        error = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  // ------------------------------------------------------- client logins
  String get _loginsUrl => '/api/clients/${widget.clientId}/logins/';

  Future<void> _addLogin() async {
    final done = await showFormDialog(
      context,
      title: 'Create client login',
      fields: const [
        FDef('username', 'Username', required: true),
        FDef('password', 'Password (min 8 characters)',
            type: FType.password, required: true),
        FDef('email', 'Email (optional)', type: FType.email),
      ],
      onSubmit: (v) async {
        try {
          await Api.instance.post(_loginsUrl, cleanPayload(v));
          return null;
        } on ApiException catch (e) {
          return e.message;
        }
      },
    );
    if (done != null && mounted) {
      snack(context, 'Login created. Share the username and password with the client.',
          error: false);
      _load();
    }
  }

  Future<void> _resetPassword(Map<String, dynamic> login) async {
    final done = await showFormDialog(
      context,
      title: 'New password for ${login['username']}',
      fields: const [
        FDef('password', 'New password (min 8 characters)',
            type: FType.password, required: true),
      ],
      onSubmit: (v) async {
        try {
          await Api.instance
              .patch('$_loginsUrl${login['id']}/', {'password': v['password']});
          return null;
        } on ApiException catch (e) {
          return e.message;
        }
      },
    );
    if (done != null && mounted) {
      snack(context, 'Password changed. The client was logged out everywhere.',
          error: false);
    }
  }

  Future<void> _toggleLogin(Map<String, dynamic> login) async {
    final enable = login['is_active'] != true;
    final ok = await guarded(
      context,
      () => Api.instance
          .patch('$_loginsUrl${login['id']}/', {'is_active': enable}),
    );
    if (ok) _load();
  }

  Future<void> _deleteLogin(Map<String, dynamic> login) async {
    final yes = await confirm(context, 'Delete login',
        'Delete the login "${login['username']}"? The client can no longer sign in.');
    if (!yes || !mounted) return;
    final ok =
        await guarded(context, () => Api.instance.delete('$_loginsUrl${login['id']}/'));
    if (ok) _load();
  }

  Widget _loginsCard() {
    return SectionCard(
      title: 'Client login',
      subtitle: 'Lets the client see their projects and progress (read-only)',
      trailing: TextButton.icon(
        onPressed: _addLogin,
        icon: const Icon(Icons.add, size: 18),
        label: const Text('Add login'),
      ),
      children: [
        if (logins.isEmpty)
          const Text('No login yet. Tap "Add login" to give this client access.',
              style: TextStyle(color: _muted)),
        for (final l in logins)
          ListTile(
            contentPadding: EdgeInsets.zero,
            dense: true,
            leading: Icon(
              l['is_active'] == true ? Icons.vpn_key_outlined : Icons.block,
              color: l['is_active'] == true ? null : Colors.red.shade400,
            ),
            title: Text(text(l['username'])),
            subtitle: Text(
              '${text(l['email'], 'no email')}  \u2022  '
              '${l['last_login'] == null ? 'never logged in' : 'last login ${fmtDateTime(l['last_login'])}'}'
              '${l['is_active'] == true ? '' : '  \u2022  disabled'}',
            ),
            trailing: PopupMenuButton<String>(
              onSelected: (action) {
                if (action == 'password') _resetPassword(l);
                if (action == 'toggle') _toggleLogin(l);
                if (action == 'delete') _deleteLogin(l);
              },
              itemBuilder: (_) => [
                const PopupMenuItem(value: 'password', child: Text('Reset password')),
                PopupMenuItem(
                  value: 'toggle',
                  child: Text(l['is_active'] == true ? 'Disable login' : 'Enable login'),
                ),
                const PopupMenuItem(value: 'delete', child: Text('Delete login')),
              ],
            ),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = client;
    return Scaffold(
      backgroundColor: const Color(0xFFF6F8FC),
      appBar: gradientAppBar(
        color: const Color(0xFF244A83),
        title: Text(c == null ? 'Client' : text(c['company_name'])),
      ),
      body: c == null
          ? (error != null
              ? Padding(padding: const EdgeInsets.all(16), child: ErrorBanner(error!))
              : const Center(child: CircularProgressIndicator()))
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(padding: const EdgeInsets.all(16), children: [
                Center(
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 760),
                    child: Column(children: [
                      SectionCard(title: 'Client information', children: [
                        InfoRow('Client ID', '${c['id']}'),
                        InfoRow('Company', text(c['company_name'])),
                        InfoRow('Contact person', text(c['contact_person'])),
                        InfoRow('Phone', text(c['phone'])),
                        InfoRow('Email', text(c['email'])),
                        InfoRow('Website', text(c['website'])),
                        InfoRow('Address', text(c['address'])),
                        InfoRow('Notes', text(c['notes'])),
                      ]),
                      if (_canManageLogins) _loginsCard(),
                      SectionCard(
                        title: 'Projects',
                        subtitle: '${projects.length} linked',
                        children: [
                          if (projects.isEmpty)
                            const Text('No projects yet.',
                                style: TextStyle(color: _muted)),
                          for (final p in projects)
                            ListTile(
                              contentPadding: EdgeInsets.zero,
                              dense: true,
                              leading: const Icon(Icons.folder_open_outlined),
                              title: Text(text(p['name'])),
                              subtitle: Text('ID ${p['id']}'),
                              trailing: StatusChip((p['status'] ?? '').toString()),
                            ),
                        ],
                      ),
                      if (leads.isNotEmpty)
                        SectionCard(
                          title: 'Lead history',
                          subtitle: 'Leads converted into this client',
                          children: [
                            for (final l in leads)
                              ListTile(
                                contentPadding: EdgeInsets.zero,
                                dense: true,
                                leading: const Icon(Icons.history),
                                title: Text(text(l['name'])),
                                subtitle: Text(
                                    'Converted ${fmtDateTime(l['converted_at'])}'),
                              ),
                          ],
                        ),
                    ]),
                  ),
                ),
              ]),
            ),
    );
  }
}
