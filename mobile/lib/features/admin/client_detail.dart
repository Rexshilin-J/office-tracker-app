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
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final c = asMap(await Api.instance.get('/api/clients/${widget.clientId}/'));
      // Projects of this client (filtered here so it works with the existing API).
      final allProjects = asMapList(await Api.instance.get('/api/projects/'));
      var ls = <Map<String, dynamic>>[];
      try {
        ls = asMapList(await Api.instance
            .get('/api/leads/', query: {'client': '${widget.clientId}'}));
      } on ApiException {
        // Roles without lead access simply see no linked leads.
      }
      if (!mounted) return;
      setState(() {
        client = c;
        projects = allProjects.where((p) => p['client'] == widget.clientId).toList();
        leads = ls;
        error = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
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
