import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../shared/ui.dart';
import 'lead_common.dart' show fmtDate;

const List<Opt> _stageStatusOpts = [
  Opt('PENDING', 'Pending'),
  Opt('IN_PROGRESS', 'In Progress'),
  Opt('COMPLETED', 'Completed'),
  Opt('ON_HOLD', 'On Hold'),
];
const List<Opt> _yesNo = [
  Opt(true, 'Yes - client-ku theriyum'),
  Opt(false, 'No - internal only'),
];
final List<Opt> _progressOpts = [
  for (var i = 0; i <= 100; i += 10) Opt(i, '$i%'),
];

/// The project's process (stages) and milestones, on the staff project screen.
/// Everyone on the project can read it; only [canManage] users can change it
/// (the server enforces the same rule). Stage progress drives the project %.
class ProjectProcessPanel extends StatefulWidget {
  final int projectId;
  final bool canManage;

  /// Called after any change, so the screen can reload the project % too.
  final VoidCallback? onChanged;

  const ProjectProcessPanel({
    super.key,
    required this.projectId,
    required this.canManage,
    this.onChanged,
  });

  @override
  State<ProjectProcessPanel> createState() => _ProjectProcessPanelState();
}

class _ProjectProcessPanelState extends State<ProjectProcessPanel> {
  List<Map<String, dynamic>> stages = [];
  List<Map<String, dynamic>> milestones = [];
  String? error;
  bool loaded = false;

  String get _base => '/api/projects/${widget.projectId}';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await Future.wait<dynamic>([
        Api.instance.get('$_base/stages/'),
        Api.instance.get('$_base/milestones/'),
      ]);
      if (!mounted) return;
      setState(() {
        stages = asMapList(r[0]);
        milestones = asMapList(r[1]);
        error = null;
        loaded = true;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  Future<void> _changed() async {
    await _load();
    widget.onChanged?.call();
  }

  // ---------------------------------------------------------------- stages
  Future<void> _stageForm([Map<String, dynamic>? st]) async {
    final saved = await showSubmitForm(
      context,
      title: st == null ? 'New stage' : 'Edit stage',
      fields: [
        FDef('name', 'Stage name', required: true, initial: st?['name']),
        FDef('description', 'Description',
            type: FType.multiline, initial: st?['description']),
        FDef('status', 'Status',
            type: FType.select,
            required: true,
            options: _stageStatusOpts,
            initial: st?['status'] ?? 'PENDING'),
        FDef('progress_percent', 'Progress',
            type: FType.select,
            required: true,
            options: _progressOpts,
            initial: st?['progress_percent'] ?? 0),
        FDef('start_date', 'Start date',
            type: FType.date, initial: st?['start_date']),
        FDef('expected_end_date', 'Expected completion',
            type: FType.date, initial: st?['expected_end_date']),
        FDef('client_update', 'Update note (client-ku theriyum)',
            initial: st?['client_update']),
      ],
      submit: (v) {
        final body = cleanPayload(
          v,
          nullable: {'start_date', 'expected_end_date'},
          text: {'description', 'client_update'},
        );
        return st == null
            ? Api.instance.post('$_base/stages/', body)
            : Api.instance.patch('$_base/stages/${st['id']}/', body);
      },
    );
    if (saved) _changed();
  }

  Future<void> _applyTemplate() async {
    if (await guarded(
        context, () => Api.instance.post('$_base/stages/apply-template/', {}))) {
      _changed();
    }
  }

  Future<void> _move(int index, int delta) async {
    final to = index + delta;
    if (to < 0 || to >= stages.length) return;
    final ids = [for (final s in stages) s['id']];
    final moved = ids.removeAt(index);
    ids.insert(to, moved);
    if (await guarded(context,
        () => Api.instance.post('$_base/stages/reorder/', {'order': ids}))) {
      _changed();
    }
  }

  Future<void> _deleteStage(Map<String, dynamic> st) async {
    if (!await confirm(context, 'Delete stage',
        '"${st['name']}" delete pannanuma? Project % maarum.')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(context,
        () => Api.instance.delete('$_base/stages/${st['id']}/'))) {
      _changed();
    }
  }

  // ------------------------------------------------------------ milestones
  Future<void> _milestoneForm([Map<String, dynamic>? m]) async {
    final saved = await showSubmitForm(
      context,
      title: m == null ? 'New milestone' : 'Edit milestone',
      fields: [
        FDef('title', 'Milestone title', required: true, initial: m?['title']),
        FDef('description', 'Description',
            type: FType.multiline, initial: m?['description']),
        FDef('target_date', 'Target date',
            type: FType.date, initial: m?['target_date']),
        FDef('status', 'Status',
            type: FType.select,
            required: true,
            options: _stageStatusOpts,
            initial: m?['status'] ?? 'PENDING'),
        FDef('stage', 'Related stage',
            type: FType.select,
            options: [
              for (final s in stages) Opt(s['id'], s['name'].toString())
            ],
            initial: m?['stage']),
        FDef('show_to_client', 'Show to client',
            type: FType.select,
            required: true,
            options: _yesNo,
            initial: m?['show_to_client'] ?? false),
      ],
      submit: (v) {
        final body = cleanPayload(
          v,
          nullable: {'stage', 'target_date'},
          text: {'description'},
        );
        return m == null
            ? Api.instance.post('$_base/milestones/', body)
            : Api.instance.patch('$_base/milestones/${m['id']}/', body);
      },
    );
    if (saved) _changed();
  }

  Future<void> _toggleMilestoneVisible(Map<String, dynamic> m) async {
    final next = m['show_to_client'] != true;
    if (await guarded(
        context,
        () => Api.instance.patch(
            '$_base/milestones/${m['id']}/', {'show_to_client': next}))) {
      _changed();
    }
  }

  Future<void> _deleteMilestone(Map<String, dynamic> m) async {
    if (!await confirm(
        context, 'Delete milestone', '"${m['title']}" delete pannanuma?')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(context,
        () => Api.instance.delete('$_base/milestones/${m['id']}/'))) {
      _changed();
    }
  }

  // ----------------------------------------------------------------- build
  @override
  Widget build(BuildContext context) {
    if (!loaded && error == null) {
      return const Card(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Center(child: CircularProgressIndicator()),
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (error != null) ErrorBanner(error!),
        _stagesCard(),
        const SizedBox(height: 12),
        _milestonesCard(),
      ],
    );
  }

  Widget _head(String title, String sub, List<Widget> actions) => Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title,
                    style: const TextStyle(
                        fontWeight: FontWeight.bold, fontSize: 15)),
                Text(sub,
                    style: TextStyle(color: Colors.grey.shade600, fontSize: 12)),
              ],
            ),
          ),
          ...actions,
        ],
      );

  Widget _stagesCard() {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _head(
              'Project process (${stages.length})',
              'Client intha stages-a timeline-a paarpaanga. Project % inga irundhu varum.',
              [
                if (widget.canManage)
                  FilledButton.tonalIcon(
                    onPressed: () => _stageForm(),
                    icon: const Icon(Icons.add, size: 18),
                    label: const Text('Stage'),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            if (stages.isEmpty) ...[
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 10),
                child: Text('Stages illa.',
                    style: TextStyle(color: Colors.grey.shade600)),
              ),
              if (widget.canManage)
                OutlinedButton.icon(
                  onPressed: _applyTemplate,
                  icon: const Icon(Icons.auto_awesome, size: 18),
                  label: const Text('Use website process template (7 stages)'),
                ),
            ],
            for (var i = 0; i < stages.length; i++) _stageTile(i, stages[i]),
          ],
        ),
      ),
    );
  }

  Widget _stageTile(int i, Map<String, dynamic> st) {
    final status = (st['status'] ?? 'PENDING').toString();
    final color = statusColor(status);
    final progress = (st['progress_percent'] ?? 0) as int;
    final start = st['start_date'];
    final expected = st['expected_end_date'];
    final actual = st['actual_end_date'];
    final note = (st['client_update'] ?? '').toString();
    final dates = [
      if (start != null || expected != null)
        '${fmtDate(start)} \u2192 ${fmtDate(expected)}',
      if (actual != null) 'Done ${fmtDate(actual)}',
    ].join('   \u2022   ');
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          CircleAvatar(
            radius: 14,
            backgroundColor: color.withValues(alpha: .15),
            child: status == 'COMPLETED'
                ? Icon(Icons.check, size: 16, color: color)
                : Text('${i + 1}',
                    style: TextStyle(
                        fontSize: 12, color: color, fontWeight: FontWeight.bold)),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(children: [
                  Expanded(
                    child: Text(st['name'].toString(),
                        style: const TextStyle(fontWeight: FontWeight.w600)),
                  ),
                  StatusChip(status),
                ]),
                const SizedBox(height: 6),
                Row(children: [
                  Expanded(
                    child: LinearProgressIndicator(
                      value: progress / 100,
                      minHeight: 6,
                      color: color,
                      borderRadius: BorderRadius.circular(6),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text('$progress%', style: const TextStyle(fontSize: 12)),
                ]),
                if (dates.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Text(dates,
                        style: TextStyle(
                            color: Colors.grey.shade600, fontSize: 12)),
                  ),
                if (note.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Text('Client note: $note',
                        style: TextStyle(
                            color: Colors.grey.shade700,
                            fontSize: 12,
                            fontStyle: FontStyle.italic)),
                  ),
              ],
            ),
          ),
          if (widget.canManage)
            PopupMenuButton<String>(
              onSelected: (v) {
                switch (v) {
                  case 'edit':
                    _stageForm(st);
                  case 'up':
                    _move(i, -1);
                  case 'down':
                    _move(i, 1);
                  case 'delete':
                    _deleteStage(st);
                }
              },
              itemBuilder: (_) => [
                const PopupMenuItem(value: 'edit', child: Text('Edit / update')),
                if (i > 0) const PopupMenuItem(value: 'up', child: Text('Move up')),
                if (i < stages.length - 1)
                  const PopupMenuItem(value: 'down', child: Text('Move down')),
                const PopupMenuItem(value: 'delete', child: Text('Delete')),
              ],
            ),
        ],
      ),
    );
  }

  Widget _milestonesCard() {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _head(
              'Milestones (${milestones.length})',
              'Client-ku "Show to client" = Yes nu irukkura milestones mattum theriyum.',
              [
                if (widget.canManage)
                  FilledButton.tonalIcon(
                    onPressed: () => _milestoneForm(),
                    icon: const Icon(Icons.add, size: 18),
                    label: const Text('Milestone'),
                  ),
              ],
            ),
            if (milestones.isEmpty)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 10),
                child: Text('Milestones illa.',
                    style: TextStyle(color: Colors.grey.shade600)),
              ),
            for (final m in milestones) _milestoneTile(m),
          ],
        ),
      ),
    );
  }

  Widget _milestoneTile(Map<String, dynamic> m) {
    final overdue = m['is_overdue'] == true;
    final visible = m['show_to_client'] == true;
    final stage = (m['stage_name'] ?? '').toString();
    return ListTile(
      contentPadding: EdgeInsets.zero,
      dense: true,
      leading: Icon(
        m['status'] == 'COMPLETED' ? Icons.flag_circle : Icons.flag_outlined,
        color: m['status'] == 'COMPLETED'
            ? Colors.green
            : overdue
                ? Colors.red
                : Colors.indigo,
      ),
      title: Text(m['title'].toString(),
          style: const TextStyle(fontWeight: FontWeight.w600)),
      subtitle: Text([
        if (m['target_date'] != null)
          '${overdue ? 'Overdue \u2022 ' : 'Target '}${fmtDate(m['target_date'])}',
        if (stage.isNotEmpty) stage,
        visible ? 'Client can see' : 'Internal',
      ].join('   \u2022   ')),
      trailing: Row(mainAxisSize: MainAxisSize.min, children: [
        StatusChip((m['status'] ?? 'PENDING').toString()),
        if (widget.canManage)
          PopupMenuButton<String>(
            onSelected: (v) {
              switch (v) {
                case 'edit':
                  _milestoneForm(m);
                case 'toggle':
                  _toggleMilestoneVisible(m);
                case 'delete':
                  _deleteMilestone(m);
              }
            },
            itemBuilder: (_) => [
              const PopupMenuItem(value: 'edit', child: Text('Edit')),
              PopupMenuItem(
                  value: 'toggle',
                  child: Text(visible ? 'Hide from client' : 'Show to client')),
              const PopupMenuItem(value: 'delete', child: Text('Delete')),
            ],
          ),
      ]),
    );
  }
}
