import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:http/http.dart' as http;

import '../../core/api.dart';
import '../../core/session.dart';
import '../../shared/ui.dart';
import 'integrations_screen.dart';
import 'lead_common.dart';
import 'lead_detail.dart';

const _ink = Color(0xFF172B4D);
const _muted = Color(0xFF718096);

/// Lead list: search, status filter, add lead, open details.
class LeadsTab extends StatefulWidget {
  final Session session;

  const LeadsTab({
    super.key,
    required this.session,
  });

  @override
  State<LeadsTab> createState() => _LeadsTabState();
}

class _LeadsTabState extends State<LeadsTab>
    with LivePolling<LeadsTab> {
  List<Map<String, dynamic>> leads = [];
  List<Map<String, dynamic>> employees = [];

  String? error;
  bool loaded = false;

  String statusFilter = '';
  String search = '';

  final _searchCtrl = TextEditingController();

  // Leads page connection settings (stored locally).
  static const _connectionUrlKey = 'leads_backend_url';
  String _backendUrl = '';
  bool _connectionChecked = false;
  bool _isConnecting = false;
  String? _connectionMessage;
  bool _connectionOk = false;

  @override
  Duration get pollInterval => const Duration(seconds: 30);

  @override
  void initState() {
    super.initState();

    _loadConnectionSettings();
    _loadEmployees();
    startPolling();
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  // Leads-only fallback: restore the saved token if the shared API client
  // has not received it yet. Does not modify other app modules.
  Future<bool> _ensureLeadToken() async {
    if (Api.instance.token != null &&
        Api.instance.token!.trim().isNotEmpty) {
      return true;
    }

    try {
      final prefs = await SharedPreferences.getInstance();
      final savedToken = prefs.getString('token');

      if (savedToken != null && savedToken.trim().isNotEmpty) {
        Api.instance.token = savedToken;
        return true;
      }
    } catch (_) {
      // Handle below with the Leads page error state.
    }

    return false;
  }


  Future<void> _loadConnectionSettings() async {
    final prefs = await SharedPreferences.getInstance();
    final saved = prefs.getString(_connectionUrlKey) ?? '';
    if (!mounted) return;
    setState(() {
      _backendUrl = saved;
      _connectionChecked = saved.isNotEmpty;
      _connectionOk = false; // Re-test when this page opens.
      _connectionMessage = saved.isEmpty
          ? 'No backend URL configured.'
          : 'Saved URL. Tap Test connection to verify it.';
    });
  }

  String _normalizeUrl(String value) {
    return value.trim().replaceAll(RegExp(r'/+$'), '');
  }

  bool _isValidBackendUrl(String value) {
    final uri = Uri.tryParse(value);
    return uri != null &&
        uri.hasAuthority &&
        (uri.scheme == 'http' || uri.scheme == 'https');
  }

  Future<bool> _testBackendUrl(String value) async {
    final url = _normalizeUrl(value);
    if (!_isValidBackendUrl(url)) {
      throw Exception('Enter a valid URL starting with http:// or https://');
    }

    final token = Api.instance.token;
    final headers = <String, String>{
      'Accept': 'application/json',
      if (token != null && token.trim().isNotEmpty)
        'Authorization': 'Token ${token.trim()}',
    };

    // Use the authenticated profile endpoint as a real server/API test.
    final response = await http
        .get(Uri.parse('$url/api/auth/me/'), headers: headers)
        .timeout(const Duration(seconds: 15));

    if (response.statusCode == 200) return true;
    if (response.statusCode == 401 || response.statusCode == 403) {
      throw Exception('Server reachable, but authentication was rejected (${response.statusCode}).');
    }
    throw Exception('Server responded with HTTP ${response.statusCode}. Check the API URL.');
  }

  Future<void> _showConnectionSettings() async {
    final controller = TextEditingController(text: _backendUrl);
    bool dialogBusy = false;
    String? dialogMessage;
    bool? dialogConnected;

    await showDialog<void>(
      context: context,
      barrierDismissible: !dialogBusy,
      builder: (dialogContext) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            Future<void> connect() async {
              final value = _normalizeUrl(controller.text);
              if (!_isValidBackendUrl(value)) {
                setDialogState(() {
                  dialogMessage = 'Please enter a valid http:// or https:// URL.';
                  dialogConnected = false;
                });
                return;
              }

              setDialogState(() {
                dialogBusy = true;
                dialogMessage = 'Checking server connection...';
                dialogConnected = null;
              });

              try {
                await _testBackendUrl(value);
                final prefs = await SharedPreferences.getInstance();
                await prefs.setString(_connectionUrlKey, value);
                if (!mounted) return;
                setState(() {
                  _backendUrl = value;
                  _connectionChecked = true;
                  _connectionOk = true;
                  _connectionMessage = 'Connected and verified successfully.';
                });
                setDialogState(() {
                  dialogBusy = false;
                  dialogConnected = true;
                  dialogMessage = 'Connection successful. Server and authentication verified.';
                });
              } catch (e) {
                setDialogState(() {
                  dialogBusy = false;
                  dialogConnected = false;
                  dialogMessage = e.toString().replaceFirst('Exception: ', '');
                });
                if (mounted) {
                  setState(() {
                    _connectionChecked = true;
                    _connectionOk = false;
                    _connectionMessage = dialogMessage;
                  });
                }
              }
            }

            Future<void> disconnect() async {
              final prefs = await SharedPreferences.getInstance();
              await prefs.remove(_connectionUrlKey);
              if (!mounted) return;
              setState(() {
                _backendUrl = '';
                _connectionChecked = false;
                _connectionOk = false;
                _connectionMessage = 'Disconnected. URL removed from saved settings.';
              });
              Navigator.of(dialogContext).pop();
            }

            return AlertDialog(
              title: const Text('Backend Connection'),
              content: SizedBox(
                width: 440,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('Backend API URL'),
                    const SizedBox(height: 8),
                    TextField(
                      controller: controller,
                      keyboardType: TextInputType.url,
                      autocorrect: false,
                      decoration: const InputDecoration(
                        hintText: 'https://your-server.com',
                        border: OutlineInputBorder(),
                        prefixIcon: Icon(Icons.link),
                      ),
                    ),
                    const SizedBox(height: 8),
                    const Text(
                      'Enter the server base URL without a trailing slash.',
                      style: TextStyle(fontSize: 12, color: _muted),
                    ),
                    if (dialogMessage != null) ...[
                      const SizedBox(height: 12),
                      Container(
                        width: double.infinity,
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: dialogConnected == true
                              ? const Color(0xFFEAF7EF)
                              : dialogConnected == false
                                  ? const Color(0xFFFFEEEE)
                                  : const Color(0xFFF2F5FA),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: Text(
                          dialogMessage!,
                          style: TextStyle(
                            color: dialogConnected == true
                                ? Colors.green.shade800
                                : dialogConnected == false
                                    ? Colors.red.shade800
                                    : _muted,
                            fontSize: 12,
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              actions: [
                TextButton(
                  onPressed: dialogBusy ? null : () => Navigator.pop(dialogContext),
                  child: const Text('Cancel'),
                ),
                if (_backendUrl.isNotEmpty)
                  TextButton(
                    onPressed: dialogBusy ? null : disconnect,
                    child: const Text('Disconnect'),
                  ),
                FilledButton.icon(
                  onPressed: dialogBusy ? null : connect,
                  icon: dialogBusy
                      ? const SizedBox(
                          width: 16, height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.link, size: 18),
                  label: Text(dialogBusy ? 'Checking...' : 'Connect'),
                ),
              ],
            );
          },
        );
      },
    );

    controller.dispose();
  }

  // --------------------------------------------------
  // LOAD EMPLOYEES
  // --------------------------------------------------

  Future<void> _loadEmployees() async {
    try {
      if (!await _ensureLeadToken()) return;

      final e = asMapList(
        await Api.instance.get('/api/auth/employees/'),
      );

      if (!mounted) return;

      setState(() {
        employees = e;
      });
    } on ApiException {
      // Lead form can work without employee list.
    }
  }

  // --------------------------------------------------
  // LOAD LEADS
  // --------------------------------------------------

  @override
  Future<void> refresh() async {
    try {
      if (!await _ensureLeadToken()) {
        if (!mounted) return;
        setState(() {
          error = 'Login token missing. Please login again.';
          loaded = true;
        });
        return;
      }

      final query = <String, String>{
        if (statusFilter.isNotEmpty)
          'status': statusFilter,
        if (search.isNotEmpty)
          'q': search,
      };

      final data = await Api.instance.get(
        '/api/leads/',
        query: query,
      );

      if (!mounted) return;

      setState(() {
        leads = asMapList(data);
        error = null;
        loaded = true;
      });
    } on ApiException catch (e) {
      if (!mounted) return;

      setState(() {
        error = e.message;
        leads = [];
        loaded = true;
      });
    }
  }

  // --------------------------------------------------
  // ADD LEAD
  // --------------------------------------------------

  Future<void> _add() async {
    final saved = await showLeadForm(
      context,
      employees: employees,
      leads: leads,
    );

    if (saved && mounted) {
      refresh();
    }
  }

  // --------------------------------------------------
  // OPEN LEAD DETAILS
  // --------------------------------------------------

  Future<void> _open(
    Map<String, dynamic> lead,
  ) async {
    final leadId = lead['id'];

    if (leadId == null) {
      return;
    }

    await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => LeadDetailScreen(
          leadId: leadId is int
              ? leadId
              : int.parse(leadId.toString()),
          session: widget.session,
          employees: employees,
        ),
      ),
    );

    if (mounted) {
      refresh();
    }
  }

  // --------------------------------------------------
  // UI
  // --------------------------------------------------

  @override
  Widget build(BuildContext context) {
    if (!loaded && error == null) {
      return const Center(
        child: CircularProgressIndicator(),
      );
    }

    return Scaffold(
      backgroundColor: Colors.transparent,

      // ADD LEAD BUTTON
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _add,
        icon: const Icon(Icons.person_add_alt_1),
        label: const Text('Lead'),
      ),

      body: RefreshIndicator(
        onRefresh: refresh,

        child: ListView(
          padding: const EdgeInsets.fromLTRB(
            16,
            14,
            16,
            90,
          ),

          children: [
            // WHATSAPP + META (Super Admin)
            if (widget.session.isSuperAdmin)
              Card(
                margin: const EdgeInsets.only(bottom: 12),
                color: Colors.white,
                elevation: 0,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                  side: const BorderSide(color: Color(0xFFE8EDF4)),
                ),
                child: ListTile(
                  leading: const Icon(Icons.chat, color: Color(0xFF169B72)),
                  title: const Text('WhatsApp & Meta',
                      style: TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: const Text(
                      'Connect WhatsApp and Facebook / Instagram Lead Ads',
                      style: TextStyle(fontSize: 12, color: _muted)),
                  trailing: const Icon(Icons.chevron_right, color: _muted),
                  onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(
                      builder: (_) => const IntegrationsScreen())),
                ),
              ),

            // CONNECTION SETTINGS
            Card(
              margin: const EdgeInsets.only(bottom: 12),
              color: Colors.white,
              elevation: 0,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(12),
                side: const BorderSide(color: Color(0xFFE8EDF4)),
              ),
              child: InkWell(
                borderRadius: BorderRadius.circular(12),
                onTap: _showConnectionSettings,
                child: Padding(
                  padding: const EdgeInsets.all(13),
                  child: Row(
                    children: [
                      Icon(
                        _connectionOk ? Icons.cloud_done_outlined : Icons.link,
                        color: _connectionOk ? Colors.green : const Color(0xFF4D63DF),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              'Backend Connection',
                              style: TextStyle(fontWeight: FontWeight.w700),
                            ),
                            const SizedBox(height: 3),
                            Text(
                              _connectionOk
                                  ? 'Connected • ${_backendUrl}'
                                  : _connectionMessage ?? 'Add server URL and connect',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 12,
                                color: _connectionOk ? Colors.green : _muted,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 8),
                      const Icon(Icons.chevron_right, color: _muted),
                    ],
                  ),
                ),
              ),
            ),

            // ERROR
            if (error != null)
              ErrorBanner(error!),

            // SEARCH
            TextField(
              controller: _searchCtrl,
              textInputAction: TextInputAction.search,

              decoration: InputDecoration(
                hintText:
                    'Search name, company, phone, email',

                prefixIcon: const Icon(
                  Icons.search,
                ),

                suffixIcon: search.isEmpty
                    ? null
                    : IconButton(
                        icon: const Icon(
                          Icons.clear,
                        ),

                        onPressed: () {
                          _searchCtrl.clear();

                          setState(() {
                            search = '';
                          });

                          refresh();
                        },
                      ),

                filled: true,
                fillColor: Colors.white,

                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(12),
                  borderSide: BorderSide.none,
                ),
              ),

              onSubmitted: (v) {
                setState(() {
                  search = v.trim();
                });

                refresh();
              },
            ),

            const SizedBox(height: 10),

            // STATUS FILTERS
            SizedBox(
              height: 38,

              child: ListView(
                scrollDirection: Axis.horizontal,

                children: [
                  for (final o in [
                    const Opt('', 'All'),
                    ...leadStatusOpts,
                    const Opt('CONVERTED', 'Converted'),
                  ])
                    Padding(
                      padding: const EdgeInsets.only(
                        right: 8,
                      ),

                      child: ChoiceChip(
                        label: Text(o.label),

                        selected:
                            statusFilter == o.value,

                        onSelected: (_) {
                          setState(() {
                            statusFilter =
                                o.value.toString();
                          });

                          refresh();
                        },
                      ),
                    ),
                ],
              ),
            ),

            const SizedBox(height: 10),

            // EMPTY STATE
            if (loaded && error == null && leads.isEmpty)
              const EmptyState('Leads illa.'),

            // LEAD LIST
            for (final l in leads)
              _LeadCard(
                lead: l,
                onTap: () => _open(l),
              ),
          ],
        ),
      ),
    );
  }
}

// ==================================================
// LEAD CARD
// ==================================================

class _LeadCard extends StatelessWidget {
  final Map<String, dynamic> lead;
  final VoidCallback onTap;

  const _LeadCard({
    required this.lead,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final status =
        (lead['status'] ?? 'NEW').toString();

    final sub = [
      if (text(
        lead['company_name'],
        '',
      ).isNotEmpty)
        lead['company_name'],

      if (text(
        lead['phone'],
        '',
      ).isNotEmpty)
        lead['phone'],
    ].join('  •  ');

    return Card(
      margin: const EdgeInsets.only(
        bottom: 10,
      ),

      color: Colors.white,
      elevation: 0,

      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),

        side: const BorderSide(
          color: Color(0xFFE8EDF4),
        ),
      ),

      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: onTap,

        child: Padding(
          padding: const EdgeInsets.all(14),

          child: Column(
            crossAxisAlignment:
                CrossAxisAlignment.start,

            children: [
              // NAME + STATUS
              Row(
                children: [
                  Expanded(
                    child: Text(
                      text(lead['name']),

                      maxLines: 1,
                      overflow:
                          TextOverflow.ellipsis,

                      style: const TextStyle(
                        fontSize: 15,
                        fontWeight:
                            FontWeight.w800,
                        color: _ink,
                      ),
                    ),
                  ),

                  const SizedBox(width: 8),

                  LeadStatusChip(status),
                ],
              ),

              // COMPANY + PHONE
              if (sub.isNotEmpty) ...[
                const SizedBox(height: 4),

                Text(
                  sub,

                  maxLines: 1,
                  overflow:
                      TextOverflow.ellipsis,

                  style: const TextStyle(
                    fontSize: 12,
                    color: _muted,
                  ),
                ),
              ],

              const SizedBox(height: 8),

              // LEAD INFORMATION
              Wrap(
                spacing: 14,
                runSpacing: 4,

                children: [
                  // SERVICE
                  if (text(
                    lead['interested_service'],
                    '',
                  ).isNotEmpty)
                    _meta(
                      Icons.design_services_outlined,
                      lead['interested_service'],
                    ),

                  // BUDGET
                  if (lead['estimated_budget'] != null)
                    _meta(
                      Icons.currency_rupee,
                      money(
                        lead['estimated_budget'],
                      ).replaceFirst('₹', ''),
                    ),

                  // EMPLOYEE
                  if (lead['assigned_to_name'] != null)
                    _meta(
                      Icons.person_outline,
                      lead['assigned_to_name'],
                    ),

                  // CONVERTED CLIENT
                  if (lead['converted_client_name'] != null)
                    _meta(
                      Icons.business,
                      lead['converted_client_name'],
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  // META INFORMATION
  Widget _meta(
    IconData icon,
    dynamic value,
  ) {
    return Row(
      mainAxisSize: MainAxisSize.min,

      children: [
        Icon(
          icon,
          size: 14,
          color: _muted,
        ),

        const SizedBox(width: 4),

        Text(
          '$value',

          style: const TextStyle(
            fontSize: 12,
            color: _muted,
          ),
        ),
      ],
    );
  }
}

// ==================================================
// ADD / EDIT LEAD FORM
// ==================================================

Future<bool> showLeadForm(
  BuildContext context, {
  Map<String, dynamic>? lead,
  required List<Map<String, dynamic>> employees,
  List<Map<String, dynamic>> leads = const [],
}) {
  final l = lead;

  // NULL / EMPTY VALUE HANDLING
  dynamic nz(dynamic value) {
    if (value == null ||
        value.toString().trim().isEmpty) {
      return null;
    }

    return value;
  }

  // --------------------------------------------------
  // SERVICE OPTIONS
  // --------------------------------------------------

  final services = <String>{
    'Website Development',
    'Mobile App',
    'Digital Marketing',
    'SEO',
    'Branding & Design',
    'Video Production',
    'Social Media Management',
  };

  for (final x in leads) {
    final value =
        (x['interested_service'] ?? '')
            .toString()
            .trim();

    if (value.isNotEmpty) {
      services.add(value);
    }
  }

  final serviceOpts = (
    services.toList()
      ..sort(
        (a, b) => a.toLowerCase().compareTo(
              b.toLowerCase(),
            ),
      )
  )
      .map(
        (value) => Opt(value, value),
      )
      .toList();

  // --------------------------------------------------
  // EMPLOYEE OPTIONS
  // --------------------------------------------------

  final assigneeIds = employeeOpts(employees)
      .map((option) => option.value)
      .toSet();

  // FIX: Get assigned employee safely
  final assignedTo = l?['assigned_to'];

  final validAssignedTo =
      assigneeIds.contains(assignedTo)
          ? assignedTo
          : null;

  // --------------------------------------------------
  // FORM
  // --------------------------------------------------

  return showSubmitForm(
    context,

    title: l == null
        ? 'New lead'
        : 'Edit lead',

    fields: [
      // NAME
      FDef(
        'name',
        'Lead name',
        required: true,
        initial: l?['name'],
      ),

      // COMPANY
      FDef(
        'company_name',
        'Company name',
        initial: l?['company_name'],
      ),

      // PHONE
      FDef(
        'phone',
        'Phone',
        initial: l?['phone'],
      ),

      // WHATSAPP
      FDef(
        'whatsapp',
        'WhatsApp number',
        initial: l?['whatsapp'],
      ),

      // EMAIL
      FDef(
        'email',
        'Email',
        type: FType.email,
        initial: l?['email'],
      ),

      // LEAD SOURCE
      FDef(
        'source',
        'Lead source',
        type: FType.select,
        required: true,
        initial: l?['source'] ?? 'OTHER',
        options: leadSourceOpts,
      ),

      // INTERESTED SERVICE
      FDef(
        'interested_service',
        'Interested service',
        type: FType.select,
        allowAdd: true,
        initial: nz(
          l?['interested_service'],
        ),
        options: serviceOpts,
      ),

      // STATUS
      FDef(
        'status',
        'Status',
        type: FType.select,
        required: true,

        initial:
            l?['status'] == 'CONVERTED'
                ? 'WON'
                : (l?['status'] ?? 'NEW'),

        options: leadStatusOpts,
      ),

      // ASSIGNED EMPLOYEE
      FDef(
        'assigned_to',
        'Assigned employee',
        type: FType.select,
        options: employeeOpts(employees),

        // FIXED LINE
        initial: validAssignedTo,
      ),

      // BUDGET
      FDef(
        'estimated_budget',
        'Estimated budget (₹)',
        initial:
            l?['estimated_budget']?.toString(),
      ),

      // CLIENT TYPE
      FDef(
        'client_type',
        'Client type',
        type: FType.select,
        required: true,
        initial: l?['client_type'] ?? 'COMPANY',
        options: clientTypeOpts,
      ),

      // INDUSTRY
      FDef(
        'industry',
        'Industry',
        initial: l?['industry'],
      ),

      // WEBSITE
      FDef(
        'website',
        'Website',
        initial: l?['website'],
      ),

      // ADDRESS
      FDef(
        'address',
        'Address',
        type: FType.multiline,
        initial: l?['address'],
      ),

      // REQUIREMENTS
      FDef(
        'requirements',
        'Requirements',
        type: FType.multiline,
        initial: l?['requirements'],
      ),

      // NOTES
      FDef(
        'notes',
        'Notes',
        type: FType.multiline,
        initial: l?['notes'],
      ),
    ],

    // --------------------------------------------------
    // SAVE
    // --------------------------------------------------

    submit: (values) {
      final body = cleanPayload(
        values,

        nullable: {
          'assigned_to',
          'estimated_budget',
        },

        text: {
          'company_name',
          'phone',
          'whatsapp',
          'email',
          'interested_service',
          'industry',
          'website',
          'address',
          'requirements',
          'notes',
        },
      );

      // CREATE LEAD
      if (l == null) {
        return Api.instance.post(
          '/api/leads/',
          body,
        );
      }

      // UPDATE LEAD
      return Api.instance.patch(
        '/api/leads/${l['id']}/',
        body,
      );
    },
  );
}