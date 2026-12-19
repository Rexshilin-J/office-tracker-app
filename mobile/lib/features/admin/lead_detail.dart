import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/session.dart';
import '../../shared/ui.dart';
import 'client_detail.dart';
import 'lead_common.dart';
import 'lead_convert.dart';
import 'lead_whatsapp.dart';
import 'leads_tab.dart';

const _ink = Color(0xFF172B4D);
const _muted = Color(0xFF718096);

/// One lead: details, status, activity history and the Convert action.
class LeadDetailScreen extends StatefulWidget {
  final int leadId;
  final Session session;
  final List<Map<String, dynamic>> employees;

  const LeadDetailScreen({
    super.key,
    required this.leadId,
    required this.session,
    required this.employees,
  });

  @override
  State<LeadDetailScreen> createState() => _LeadDetailScreenState();
}

class _LeadDetailScreenState extends State<LeadDetailScreen>
    with LivePolling<LeadDetailScreen> {
  Map<String, dynamic>? lead;
  String? error;

  @override
  Duration get pollInterval => const Duration(seconds: 15);

  @override
  void initState() {
    super.initState();
    startPolling();
  }

  @override
  Future<void> refresh() async {
    try {
      final d = asMap(await Api.instance.get('/api/leads/${widget.leadId}/'));
      if (!mounted) return;
      setState(() {
        lead = d;
        error = null;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.status == 404) {
        Navigator.pop(context);
        return;
      }
      setState(() => error = e.message);
    }
  }

  bool get _converted => lead?['status'] == 'CONVERTED';
  bool get _canConvert => widget.session.isSuperAdmin;

  Future<void> _edit() async {
    final saved = await showLeadForm(context,
        lead: lead, employees: widget.employees);
    if (saved) refresh();
  }

  Future<void> _setStatus(String status) async {
    if (await guarded(context,
        () => Api.instance.patch('/api/leads/${widget.leadId}/', {'status': status}))) {
      refresh();
    }
  }

  Future<void> _addNote() async {
    final saved = await showSubmitForm(
      context,
      title: 'Add to history',
      fields: const [
        FDef('activity_type', 'Type',
            type: FType.select,
            required: true,
            initial: 'NOTE',
            options: [Opt('NOTE', 'Note'), Opt('FOLLOW_UP', 'Follow-up done')]),
        FDef('message', 'Details', type: FType.multiline, required: true),
      ],
      submit: (v) => Api.instance.post('/api/leads/${widget.leadId}/activities/', v),
    );
    if (saved) refresh();
  }

  Future<void> _delete() async {
    if (!await confirm(context, 'Delete lead',
        '"${lead?['name']}" permanent-a delete aagum. Continue?')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(
        context, () => Api.instance.delete('/api/leads/${widget.leadId}/'))) {
      if (mounted) Navigator.pop(context);
    }
  }

  Future<void> _convert() async {
    final l = lead;
    if (l == null) return;
    final done = await Navigator.push<bool>(
      context,
      MaterialPageRoute(
        builder: (_) => LeadConvertScreen(
          lead: l,
          session: widget.session,
          employees: widget.employees,
        ),
      ),
    );
    if (done == true && mounted) refresh();
  }

  Future<void> _openClient() async {
    final id = lead?['converted_client'];
    if (id == null) return;
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => ClientDetailScreen(clientId: id as int)),
    );
  }

  @override
  Widget build(BuildContext context) {
    final l = lead;
    return Scaffold(
      backgroundColor: const Color(0xFFF6F8FC),
      appBar: gradientAppBar(
        color: const Color(0xFF244A83),
        title: Text(l == null ? 'Lead' : text(l['name'])),
        actions: [
          if (l != null && !_converted)
            PopupMenuButton<String>(
              icon: const Icon(Icons.more_vert),
              onSelected: (v) {
                if (v == 'edit') _edit();
                if (v == 'delete') _delete();
              },
              itemBuilder: (_) => const [
                PopupMenuItem(value: 'edit', child: Text('Edit')),
                PopupMenuItem(value: 'delete', child: Text('Delete')),
              ],
            ),
        ],
      ),
      body: l == null
          ? (error != null
              ? Padding(padding: const EdgeInsets.all(16), child: ErrorBanner(error!))
              : const Center(child: CircularProgressIndicator()))
          : RefreshIndicator(
              onRefresh: refresh,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 760),
                      child: Column(children: [
                        if (error != null) ErrorBanner(error!),
                        _header(l),
                        _convertBox(l),
                        _info(l),
                        LeadWhatsAppCard(leadId: widget.leadId),
                        _history(l),
                      ]),
                    ),
                  ),
                ],
              ),
            ),
    );
  }

  Widget _header(Map<String, dynamic> l) {
    final status = l['status'].toString();
    return SectionCard(
      title: text(l['name']),
      subtitle: text(l['company_name'], 'No company'),
      trailing: LeadStatusChip(status),
      children: [
        if (!_converted)
          Wrap(spacing: 8, runSpacing: 6, children: [
            for (final o in leadStatusOpts)
              ChoiceChip(
                label: Text(o.label),
                selected: status == o.value,
                onSelected: status == o.value
                    ? null
                    : (_) => _setStatus(o.value as String),
              ),
          ])
        else
          const Text('This lead is converted. Its details are locked.',
              style: TextStyle(fontSize: 12, color: _muted)),
      ],
    );
  }

  Widget _convertBox(Map<String, dynamic> l) {
    if (_converted) {
      return SectionCard(
        title: 'Converted',
        subtitle: '${fmtDateTime(l['converted_at'])}'
            '${l['converted_by_name'] != null ? '  \u2022  by ${l['converted_by_name']}' : ''}',
        children: [
          InfoRow('Client', text(l['converted_client_name'])),
          if (l['converted_project'] != null)
            InfoRow('Project', text(l['converted_project_name'])),
          const SizedBox(height: 8),
          Row(children: [
            if (l['converted_client'] != null)
              FilledButton.icon(
                onPressed: _openClient,
                icon: const Icon(Icons.business, size: 18),
                label: const Text('View client'),
              ),
          ]),
        ],
      );
    }
    if (l['status'] != 'WON') {
      return SectionCard(
        title: 'Convert to client',
        children: const [
          Text('Mark this lead as WON to convert it into a client.',
              style: TextStyle(fontSize: 13, color: _muted)),
        ],
      );
    }
    return SectionCard(
      title: 'Ready to convert',
      subtitle: 'This lead is won. Create the client (and a project) now.',
      children: [
        if (_canConvert)
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: _convert,
              icon: const Icon(Icons.swap_horiz_rounded),
              label: const Text('Convert to Client'),
            ),
          )
        else
          const Text('Only an admin can convert a lead.',
              style: TextStyle(fontSize: 13, color: _muted)),
      ],
    );
  }

  Widget _info(Map<String, dynamic> l) => SectionCard(
        title: 'Lead information',
        children: [
          InfoRow('Lead name', text(l['name'])),
          InfoRow('Company', text(l['company_name'])),
          InfoRow('Phone', text(l['phone'])),
          InfoRow('WhatsApp', text(l['whatsapp'])),
          InfoRow('Email', text(l['email'])),
          InfoRow('Lead source', text(l['source_label'])),
          InfoRow('Interested service', text(l['interested_service'])),
          InfoRow('Status', text(l['status_label'])),
          InfoRow('Assigned to', text(l['assigned_to_name'])),
          InfoRow('Estimated budget', money(l['estimated_budget'])),
          InfoRow('Website', text(l['website'])),
          InfoRow('Industry', text(l['industry'])),
          InfoRow('Address', text(l['address'])),
          InfoRow('Requirements', text(l['requirements'])),
          InfoRow('Notes', text(l['notes'])),
          InfoRow('Created', fmtDateTime(l['created_at'])),
        ],
      );

  Widget _history(Map<String, dynamic> l) {
    final acts = asMapList(l['activities']).reversed.toList();
    return SectionCard(
      title: 'Activity history',
      subtitle: 'Kept even after the lead is converted',
      trailing: _converted
          ? null
          : TextButton.icon(
              onPressed: _addNote,
              icon: const Icon(Icons.add, size: 18),
              label: const Text('Add'),
            ),
      children: [
        if (acts.isEmpty)
          const Text('No activity yet.', style: TextStyle(color: _muted)),
        for (var i = 0; i < acts.length; i++)
          _ActivityTile(item: acts[i], last: i == acts.length - 1),
      ],
    );
  }
}

class _ActivityTile extends StatelessWidget {
  final Map<String, dynamic> item;
  final bool last;
  const _ActivityTile({required this.item, required this.last});

  IconData get _icon {
    switch (item['activity_type']) {
      case 'CREATED':
        return Icons.fiber_new_rounded;
      case 'ASSIGNED':
        return Icons.person_add_alt_1;
      case 'FOLLOW_UP':
        return Icons.phone_callback_outlined;
      case 'STATUS_CHANGED':
        return Icons.flag_outlined;
      case 'CONVERTED_TO_CLIENT':
      case 'LINKED_TO_CLIENT':
        return Icons.business;
      case 'PROJECT_CREATED':
        return Icons.folder_open_outlined;
      default:
        return Icons.notes_outlined;
    }
  }

  @override
  Widget build(BuildContext context) => IntrinsicHeight(
        child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SizedBox(
            width: 34,
            child: Column(children: [
              Container(
                width: 28,
                height: 28,
                decoration: BoxDecoration(
                  color: const Color(0xFFEAF1FF),
                  borderRadius: BorderRadius.circular(9),
                ),
                child: Icon(_icon, size: 16, color: const Color(0xFF356AE6)),
              ),
              if (!last)
                Expanded(child: Container(width: 1.5, color: const Color(0xFFE8EDF4))),
            ]),
          ),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(left: 8, bottom: 14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(text(item['message']),
                    style: const TextStyle(
                        fontSize: 13, fontWeight: FontWeight.w600, color: _ink)),
                const SizedBox(height: 2),
                Text(
                  '${fmtDateTime(item['created_at'])}'
                  '${item['created_by_name'] != null ? '  \u2022  ${item['created_by_name']}' : ''}',
                  style: const TextStyle(fontSize: 11, color: _muted),
                ),
              ]),
            ),
          ),
        ]),
      );
}
