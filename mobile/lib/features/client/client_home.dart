import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/session.dart';
import '../../shared/ui.dart';
import '../admin/lead_common.dart' show InfoRow, SectionCard, fmtDate, text;

const Color _ink = Color(0xFF172B4D);
const Color _muted = Color(0xFF718096);
const Color _accent = Color(0xFF0F766E);
const Color _blue = Color(0xFF356AE6);
const Color _green = Color(0xFF169B72);
const Color _amber = Color(0xFFE5A43B);
const Color _red = Color(0xFFD64545);
const Color _line = Color(0xFFE8EDF4);

int _n(dynamic v) => v is num ? v.toInt() : int.tryParse('${v ?? ''}') ?? 0;

/// The client (customer) dashboard: how their projects and tasks stand, what is
/// due next and what was finished recently. Read-only. Everything comes from
/// /api/client-portal/overview/, which only ever returns this client's own data
/// (no assignees, hours, expenses or internal notes).
class ClientHome extends StatefulWidget {
  final Session session;
  const ClientHome({super.key, required this.session});

  @override
  State<ClientHome> createState() => _ClientHomeState();
}

class _ClientHomeState extends State<ClientHome> with LivePolling<ClientHome> {
  Map<String, dynamic> client = {};
  Map<String, dynamic> summary = {};
  Map<String, dynamic> taskStatus = {};
  List<Map<String, dynamic>> projects = [];
  List<Map<String, dynamic>> weekly = [];
  List<Map<String, dynamic>> upcomingTasks = [];
  List<Map<String, dynamic>> upcomingProjects = [];
  List<Map<String, dynamic>> recentDone = [];
  List<Map<String, dynamic>> upcomingMilestones = [];
  String? error;
  bool loaded = false;
  String _filter = 'ALL';

  @override
  Duration get pollInterval => const Duration(seconds: 30);

  @override
  void initState() {
    super.initState();
    widget.session.addListener(_onSessionChanged);
    startPolling();
  }

  @override
  void dispose() {
    widget.session.removeListener(_onSessionChanged);
    super.dispose();
  }

  /// If the session ends while a detail screen is open, go back to Login.
  void _onSessionChanged() {
    if (!widget.session.loggedIn && mounted) {
      Navigator.of(context).popUntil((route) => route.isFirst);
    }
  }

  @override
  Future<void> refresh() async {
    try {
      final data = asMap(await Api.instance.get('/api/client-portal/overview/'));
      if (!mounted) return;
      setState(() {
        client = asMap(data['client']);
        summary = asMap(data['summary']);
        taskStatus = asMap(data['task_status']);
        projects = asMapList(data['projects']);
        weekly = asMapList(data['weekly_completed']);
        upcomingTasks = asMapList(data['upcoming_tasks']);
        upcomingProjects = asMapList(data['upcoming_deadlines']);
        recentDone = asMapList(data['recent_completed']);
        upcomingMilestones = asMapList(data['upcoming_milestones']);
        error = null;
        loaded = true;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  Future<void> _logout() async {
    if (await confirm(context, 'Logout', 'Logout pannanuma?')) {
      widget.session.logout();
    }
  }

  Future<void> _open(int projectId) async {
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => ClientProjectScreen(projectId: projectId),
      ),
    );
    if (mounted) refresh();
  }

  @override
  Widget build(BuildContext context) {
    final company = text(client['company_name'], 'My projects');
    return Scaffold(
      backgroundColor: const Color(0xFFF6F8FC),
      appBar: gradientAppBar(
        color: _accent,
        title: Text(company),
        actions: [
          IconButton(
            tooltip: 'Logout',
            icon: const Icon(Icons.logout),
            onPressed: _logout,
          ),
        ],
      ),
      body: !loaded && error == null
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: refresh,
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 16, 16, 28),
                children: [
                  Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 1000),
                      child: _content(),
                    ),
                  ),
                ],
              ),
            ),
    );
  }

  Widget _content() {
    final now = DateTime.now();
    final greeting = now.hour < 12
        ? 'Good morning'
        : now.hour < 17
            ? 'Good afternoon'
            : 'Good evening';
    final who = text(client['contact_person'], widget.session.username);
    final width = MediaQuery.sizeOf(context).width;
    final kpiCols = width >= 700 ? 4 : 2;

    final kpis = <_Kpi>[
      _Kpi('Total Projects', '${_n(summary['projects'])}',
          Icons.folder_outlined, const Color(0xFF7257C8)),
      _Kpi('Active', '${_n(summary['active'])}',
          Icons.play_circle_outline, _blue),
      _Kpi('Completed', '${_n(summary['completed'])}',
          Icons.task_alt_outlined, _green),
      _Kpi('Overdue Tasks', '${_n(summary['tasks_overdue'])}',
          Icons.schedule, _n(summary['tasks_overdue']) > 0 ? _red : _muted),
    ];

    final percent = _n(summary['progress_percent']);
    final progressPanel = _Panel(
      title: 'Overall Progress',
      subtitle: 'Average across your projects',
      child: SizedBox(
        height: 170,
        child: Center(child: _Ring(percent: percent)),
      ),
    );
    final statusPanel = _Panel(
      title: 'Task Status',
      subtitle: 'Where all your tasks stand',
      child: SizedBox(height: 170, child: _TaskDonut(status: taskStatus)),
    );
    final weeklyPanel = _Panel(
      title: 'Work Completed',
      subtitle: 'Tasks finished per week (last 6 weeks)',
      child: SizedBox(height: 170, child: _WeeklyBars(rows: weekly)),
    );
    final milestonePanel = _Panel(
      title: 'Upcoming Milestones',
      subtitle: 'Key dates for your projects',
      child: upcomingMilestones.isEmpty
          ? const _EmptyLine('No upcoming milestones')
          : Column(children: [
              for (var i = 0; i < upcomingMilestones.length; i++)
                _MilestoneRow(
                  milestone: upcomingMilestones[i],
                  showProject: true,
                  last: i == upcomingMilestones.length - 1,
                  onTap: () => _open(_n(upcomingMilestones[i]['project_id'])),
                ),
            ]),
    );
    // Project deadlines + task due dates in one list, soonest (or most
    // overdue) first, so the client always sees what is coming up.
    final deadlineItems = <Map<String, dynamic>>[
      for (final d in upcomingProjects)
        {
          'title': d['name'],
          'sub_title': 'Project deadline',
          'project_id': d['id'],
          'project_name': '',
          'status': d['status'],
          'due_date': d['deadline'],
          'is_overdue': _n(d['days_left']) < 0,
        },
      ...upcomingTasks,
    ]..sort((a, b) =>
        (a['due_date'] ?? '').toString().compareTo((b['due_date'] ?? '').toString()));
    final shownDeadlines = deadlineItems.take(6).toList();
    final deadlinePanel = _Panel(
      title: 'Upcoming Deadlines',
      subtitle: 'Projects and tasks that are due',
      child: shownDeadlines.isEmpty
          ? const _EmptyLine('No upcoming deadlines')
          : Column(children: [
              for (var i = 0; i < shownDeadlines.length; i++)
                _TaskRow(
                  task: shownDeadlines[i],
                  last: i == shownDeadlines.length - 1,
                  onTap: () => _open(_n(shownDeadlines[i]['project_id'])),
                ),
            ]),
    );
    final donePanel = _Panel(
      title: 'Recently Completed',
      subtitle: 'Latest finished work',
      child: recentDone.isEmpty
          ? const _EmptyLine('Nothing completed yet')
          : Column(children: [
              for (var i = 0; i < recentDone.length; i++)
                _TaskRow(
                  task: recentDone[i],
                  done: true,
                  last: i == recentDone.length - 1,
                  onTap: () => _open(_n(recentDone[i]['project_id'])),
                ),
            ]),
    );

    final shown = _filter == 'ALL'
        ? projects
        : projects.where((p) => p['status'] == _filter).toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (error != null) ErrorBanner(error!),
        Row(children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('$greeting, $who',
                    style: const TextStyle(
                        fontSize: 22, fontWeight: FontWeight.w800, color: _ink)),
                const SizedBox(height: 4),
                const Text('Here is where your projects stand.',
                    style: TextStyle(color: _muted, fontSize: 13)),
              ],
            ),
          ),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 8),
            decoration: BoxDecoration(
                color: const Color(0xFFE6F4F1),
                borderRadius: BorderRadius.circular(20)),
            child: const Row(children: [
              Icon(Icons.circle, color: _green, size: 8),
              SizedBox(width: 7),
              Text('Live',
                  style: TextStyle(
                      color: _accent, fontWeight: FontWeight.w600, fontSize: 12)),
            ]),
          ),
        ]),
        const SizedBox(height: 18),
        _kpiGrid(kpis, kpiCols),
        const SizedBox(height: 16),
        _twoUp(width, progressPanel, statusPanel),
        const SizedBox(height: 16),
        weeklyPanel,
        const SizedBox(height: 16),
        milestonePanel,
        const SizedBox(height: 16),
        _twoUp(width, deadlinePanel, donePanel),
        const SizedBox(height: 22),
        Row(children: [
          const Expanded(
            child: Text('Your Projects',
                style: TextStyle(
                    fontSize: 17, fontWeight: FontWeight.w800, color: _ink)),
          ),
          Text('${shown.length} of ${projects.length}',
              style: const TextStyle(color: _muted, fontSize: 12)),
        ]),
        const SizedBox(height: 10),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(children: [
            for (final f in const [
              ['ALL', 'All'],
              ['IN_PROGRESS', 'In Progress'],
              ['PLANNING', 'Planning'],
              ['ON_HOLD', 'On Hold'],
              ['COMPLETED', 'Completed'],
            ])
              Padding(
                padding: const EdgeInsets.only(right: 8),
                child: ChoiceChip(
                  label: Text(f[1]),
                  selected: _filter == f[0],
                  onSelected: (_) => setState(() => _filter = f[0]),
                ),
              ),
          ]),
        ),
        const SizedBox(height: 10),
        if (shown.isEmpty && loaded)
          const EmptyState('No projects here.')
        else
          for (final p in shown)
            _ProjectCard(project: p, onTap: () => _open(_n(p['id']))),
      ],
    );
  }

  /// KPI cards in equal-height rows. Height follows the content (no fixed
  /// pixel height), so larger fonts / narrow screens can never overflow.
  Widget _kpiGrid(List<_Kpi> items, int cols) {
    final rows = <Widget>[];
    for (var i = 0; i < items.length; i += cols) {
      final slice = items.skip(i).take(cols).toList();
      rows.add(Padding(
        padding: EdgeInsets.only(top: i == 0 ? 0 : 12),
        child: IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (var j = 0; j < cols; j++) ...[
                if (j > 0) const SizedBox(width: 12),
                Expanded(
                  child: j < slice.length
                      ? _KpiCard(item: slice[j])
                      : const SizedBox.shrink(),
                ),
              ],
            ],
          ),
        ),
      ));
    }
    return Column(children: rows);
  }

  Widget _twoUp(double width, Widget a, Widget b) {
    if (width >= 760) {
      return Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(child: a),
          const SizedBox(width: 14),
          Expanded(child: b),
        ],
      );
    }
    return Column(children: [a, const SizedBox(height: 16), b]);
  }
}

// ------------------------------------------------------------------ widgets

class _Kpi {
  final String label, value;
  final IconData icon;
  final Color color;
  const _Kpi(this.label, this.value, this.icon, this.color);
}

class _KpiCard extends StatelessWidget {
  final _Kpi item;
  const _KpiCard({required this.item});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(15),
        border: Border.all(color: _line),
        boxShadow: const [
          BoxShadow(color: Color(0x080B1F44), blurRadius: 12, offset: Offset(0, 3))
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 32,
            height: 32,
            decoration: BoxDecoration(
                color: item.color.withValues(alpha: .10),
                borderRadius: BorderRadius.circular(10)),
            child: Icon(item.icon, color: item.color, size: 19),
          ),
          const SizedBox(height: 10),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Text(item.value,
                style: const TextStyle(
                    fontSize: 25, fontWeight: FontWeight.w800, color: _ink)),
          ),
          const SizedBox(height: 2),
          Text(item.label,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                  fontSize: 12, color: _muted, fontWeight: FontWeight.w600)),
        ],
      ),
    );
  }
}

class _Panel extends StatelessWidget {
  final String title, subtitle;
  final Widget child;
  const _Panel({required this.title, required this.subtitle, required this.child});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: _line),
        boxShadow: const [
          BoxShadow(color: Color(0x070B1F44), blurRadius: 12, offset: Offset(0, 3))
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title,
              style: const TextStyle(
                  fontSize: 16, fontWeight: FontWeight.w800, color: _ink)),
          const SizedBox(height: 3),
          Text(subtitle, style: const TextStyle(fontSize: 12, color: _muted)),
          const SizedBox(height: 14),
          child,
        ],
      ),
    );
  }
}

class _EmptyLine extends StatelessWidget {
  final String label;
  const _EmptyLine(this.label);

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 28),
        child: Center(
          child: Text(label,
              style: const TextStyle(color: _muted, fontSize: 13)),
        ),
      );
}

/// Big circular progress with the percentage in the middle.
class _Ring extends StatelessWidget {
  final int percent;
  const _Ring({required this.percent});

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 150,
      height: 150,
      child: CustomPaint(
        painter: _RingPainter(percent.clamp(0, 100) / 100.0),
        child: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text('$percent%',
                  style: const TextStyle(
                      fontSize: 30, fontWeight: FontWeight.w800, color: _ink)),
              const Text('Complete',
                  style: TextStyle(fontSize: 11, color: _muted)),
            ],
          ),
        ),
      ),
    );
  }
}

class _RingPainter extends CustomPainter {
  final double value;
  _RingPainter(this.value);

  @override
  void paint(Canvas canvas, Size size) {
    final rect = (Offset.zero & size).deflate(10);
    final base = Paint()
      ..color = const Color(0xFFE2E8F0)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 14;
    canvas.drawArc(rect, 0, math.pi * 2, false, base);
    if (value <= 0) return;
    final fg = Paint()
      ..color = _accent
      ..style = PaintingStyle.stroke
      ..strokeWidth = 14
      ..strokeCap = StrokeCap.round;
    canvas.drawArc(rect, -math.pi / 2, math.pi * 2 * value, false, fg);
  }

  @override
  bool shouldRepaint(covariant _RingPainter old) => old.value != value;
}

class _TaskDonut extends StatelessWidget {
  final Map<String, dynamic> status;
  const _TaskDonut({required this.status});

  @override
  Widget build(BuildContext context) {
    final values = [
      _n(status['completed']),
      _n(status['in_progress']),
      _n(status['in_review']),
      _n(status['todo']),
    ];
    const labels = ['Completed', 'In Progress', 'In Review', 'To Do'];
    const colors = [_green, _blue, Color(0xFF7257C8), _amber];
    final total = values.fold<int>(0, (a, b) => a + b);
    return Row(children: [
      SizedBox(
        width: 130,
        height: 130,
        child: CustomPaint(
          painter: _DonutPainter(values, colors),
          child: Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text('$total',
                    style: const TextStyle(
                        fontSize: 23, fontWeight: FontWeight.w800, color: _ink)),
                const Text('Tasks',
                    style: TextStyle(fontSize: 10, color: _muted)),
              ],
            ),
          ),
        ),
      ),
      const SizedBox(width: 18),
      Expanded(
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            for (var i = 0; i < labels.length; i++)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 5),
                child: Row(children: [
                  Container(
                    width: 9,
                    height: 9,
                    decoration: BoxDecoration(
                        color: colors[i], borderRadius: BorderRadius.circular(3)),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(labels[i],
                        style: const TextStyle(fontSize: 12, color: _muted)),
                  ),
                  Text('${values[i]}',
                      style: const TextStyle(
                          fontWeight: FontWeight.w700, color: _ink)),
                ]),
              ),
          ],
        ),
      ),
    ]);
  }
}

class _DonutPainter extends CustomPainter {
  final List<int> values;
  final List<Color> colors;
  _DonutPainter(this.values, this.colors);

  @override
  void paint(Canvas canvas, Size size) {
    final rect = (Offset.zero & size).deflate(9);
    final total = values.fold<int>(0, (a, b) => a + b);
    if (total == 0) {
      canvas.drawArc(
          rect,
          0,
          math.pi * 2,
          false,
          Paint()
            ..color = const Color(0xFFE2E8F0)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 15);
      return;
    }
    var start = -math.pi / 2;
    for (var i = 0; i < values.length; i++) {
      if (values[i] == 0) continue;
      final sweep = values[i] / total * math.pi * 2;
      final gap = values.where((v) => v > 0).length > 1 ? 0.035 : 0.0;
      canvas.drawArc(
        rect,
        start,
        math.max(sweep - gap, 0.001),
        false,
        Paint()
          ..color = colors[i]
          ..style = PaintingStyle.stroke
          ..strokeWidth = 15
          ..strokeCap = StrokeCap.round,
      );
      start += sweep;
    }
  }

  @override
  bool shouldRepaint(covariant _DonutPainter old) => old.values != values;
}

class _WeeklyBars extends StatelessWidget {
  final List<Map<String, dynamic>> rows;
  const _WeeklyBars({required this.rows});

  @override
  Widget build(BuildContext context) {
    if (rows.isEmpty) return const _EmptyLine('No data yet');
    final maxV = rows.map((r) => _n(r['completed'])).fold<int>(1, math.max);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        for (final r in rows)
          Expanded(
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
                  Text('${_n(r['completed'])}',
                      style: const TextStyle(fontSize: 11, color: _muted)),
                  const SizedBox(height: 6),
                  Expanded(
                    child: Align(
                      alignment: Alignment.bottomCenter,
                      child: FractionallySizedBox(
                        heightFactor: math.max(_n(r['completed']) / maxV, 0.03),
                        child: Container(
                          constraints: const BoxConstraints(maxWidth: 30),
                          decoration: BoxDecoration(
                            color: _n(r['completed']) == 0
                                ? const Color(0xFFE2E8F0)
                                : _accent,
                            borderRadius: BorderRadius.circular(6),
                          ),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(text(r['label'], ''),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 10, color: _muted)),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

/// One task line in the "Upcoming deadlines" / "Recently completed" panels.
class _TaskRow extends StatelessWidget {
  final Map<String, dynamic> task;
  final bool done;
  final bool last;
  final VoidCallback onTap;
  const _TaskRow({
    required this.task,
    required this.last,
    required this.onTap,
    this.done = false,
  });

  @override
  Widget build(BuildContext context) {
    final overdue = task['is_overdue'] == true;
    final when = done ? fmtDate(task['completed_at']) : fmtDate(task['due_date']);
    return Column(children: [
      ListTile(
        onTap: onTap,
        contentPadding: EdgeInsets.zero,
        dense: true,
        leading: Container(
          width: 34,
          height: 34,
          decoration: BoxDecoration(
            color: (done ? _green : overdue ? _red : _blue).withValues(alpha: .10),
            borderRadius: BorderRadius.circular(10),
          ),
          child: Icon(
            done
                ? Icons.check_circle_outline
                : overdue
                    ? Icons.warning_amber_rounded
                    : Icons.event_outlined,
            size: 18,
            color: done ? _green : overdue ? _red : _blue,
          ),
        ),
        title: Text(taskHeading(task),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(
                fontSize: 13, fontWeight: FontWeight.w700, color: _ink)),
        subtitle: Text(
          [
            text(task['project_name'], ''),
            '${done ? 'Done' : overdue ? 'Overdue' : 'Due'} $when',
          ].where((x) => x.isNotEmpty).join('  \u2022  '),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: TextStyle(
              fontSize: 11, color: overdue && !done ? _red : _muted),
        ),
      ),
      if (!last) const Divider(height: 1),
    ]);
  }
}

class _ProgressBar extends StatelessWidget {
  final int percent;
  const _ProgressBar(this.percent);

  @override
  Widget build(BuildContext context) {
    final value = (percent.clamp(0, 100)) / 100.0;
    return Row(
      children: [
        Expanded(
          child: LinearProgressIndicator(
            value: value,
            minHeight: 8,
            borderRadius: BorderRadius.circular(8),
            color: _accent,
            backgroundColor: const Color(0xFFE2E8F0),
          ),
        ),
        const SizedBox(width: 10),
        Text('$percent%',
            style: const TextStyle(fontWeight: FontWeight.w800, color: _ink)),
      ],
    );
  }
}

class _ProjectCard extends StatelessWidget {
  final Map<String, dynamic> project;
  final VoidCallback onTap;
  const _ProjectCard({required this.project, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final p = project;
    final overdue = p['is_overdue'] == true;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(text(p['name']),
                        style: const TextStyle(
                            fontSize: 16,
                            fontWeight: FontWeight.w800,
                            color: _ink)),
                  ),
                  StatusChip((p['status'] ?? '').toString()),
                ],
              ),
              const SizedBox(height: 10),
              _ProgressBar(_n(p['progress_percent'])),
              const SizedBox(height: 8),
              Row(
                children: [
                  Text(
                    '${_n(p['completed_tasks'])} of ${_n(p['total_tasks'])} tasks done',
                    style: const TextStyle(fontSize: 12, color: _muted),
                  ),
                  const Spacer(),
                  if (p['deadline'] != null)
                    Text(
                      overdue
                          ? 'Overdue \u2022 ${fmtDate(p['deadline'])}'
                          : 'Due ${fmtDate(p['deadline'])}',
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: overdue ? Colors.red.shade700 : _muted,
                      ),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// One project: key facts and every task with its status (read-only).
class ClientProjectScreen extends StatefulWidget {
  final int projectId;
  const ClientProjectScreen({super.key, required this.projectId});

  @override
  State<ClientProjectScreen> createState() => _ClientProjectScreenState();
}

class _ClientProjectScreenState extends State<ClientProjectScreen>
    with LivePolling<ClientProjectScreen> {
  Map<String, dynamic>? project;
  String? error;

  @override
  Duration get pollInterval => const Duration(seconds: 30);

  @override
  void initState() {
    super.initState();
    startPolling();
  }

  @override
  Future<void> refresh() async {
    try {
      final data = asMap(
          await Api.instance.get('/api/client-portal/projects/${widget.projectId}/'));
      if (!mounted) return;
      setState(() {
        project = data;
        error = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = project;
    return Scaffold(
      backgroundColor: const Color(0xFFF6F8FC),
      appBar: gradientAppBar(
        color: _accent,
        title: Text(p == null ? 'Project' : text(p['name'])),
      ),
      body: p == null
          ? (error != null
              ? Padding(
                  padding: const EdgeInsets.all(16), child: ErrorBanner(error!))
              : const Center(child: CircularProgressIndicator()))
          : RefreshIndicator(
              onRefresh: refresh,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 760),
                      child: _body(p),
                    ),
                  ),
                ],
              ),
            ),
    );
  }

  Widget _body(Map<String, dynamic> p) {
    final tasks = asMapList(p['tasks']);
    final stages = asMapList(p['stages']);
    final milestones = asMapList(p['milestones']);
    final staged = _n(p['stage_count']);
    return Column(
      children: [
        if (error != null) ErrorBanner(error!),
        SectionCard(
          title: 'Progress',
          subtitle: staged > 0
              ? 'Based on $staged project stages'
              : '${p['completed_tasks'] ?? 0} of ${p['total_tasks'] ?? 0} tasks completed',
          trailing: StatusChip((p['status'] ?? '').toString()),
          children: [
            _ProgressBar(_n(p['progress_percent'])),
            const SizedBox(height: 12),
            InfoRow('Priority', pretty((p['priority'] ?? '').toString())),
            InfoRow('Start date', fmtDate(p['start_date'])),
            InfoRow('Deadline', fmtDate(p['deadline'])),
            InfoRow('Project manager', text(p['project_manager_name'])),
            if (text(p['description'], '').isNotEmpty)
              InfoRow('About', text(p['description'])),
          ],
        ),
        SectionCard(
          title: 'Project Process',
          subtitle: stages.isEmpty
              ? 'Stages will appear here'
              : '${stages.where((s) => s['status'] == 'COMPLETED').length} of ${stages.length} stages completed',
          children: [
            if (stages.isEmpty)
              const Text('The project process has not been set up yet.',
                  style: TextStyle(color: _muted)),
            _StageTimeline(stages: stages),
          ],
        ),
        SectionCard(
          title: 'Milestones & Deadlines',
          subtitle: '${milestones.length} in total',
          children: [
            if (milestones.isEmpty)
              const Text('No milestones shared yet.',
                  style: TextStyle(color: _muted)),
            for (var i = 0; i < milestones.length; i++)
              _MilestoneRow(
                milestone: milestones[i],
                last: i == milestones.length - 1,
              ),
          ],
        ),
        SectionCard(
          title: 'Tasks',
          subtitle: tasks.isEmpty
              ? 'Tasks shared with you'
              : '${tasks.length} shared with you',
          children: [
            if (tasks.isEmpty)
              const Text('No tasks have been shared yet.',
                  style: TextStyle(color: _muted)),
            for (final t in tasks)
              ListTile(
                contentPadding: EdgeInsets.zero,
                dense: true,
                title: Text(taskHeading(t)),
                subtitle: t['due_date'] == null
                    ? null
                    : Text('Due ${fmtDate(t['due_date'])}'),
                trailing: StatusChip((t['status'] ?? '').toString()),
              ),
          ],
        ),
      ],
    );
  }
}

/// Vertical timeline of the project's stages (read-only).
class _StageTimeline extends StatelessWidget {
  final List<Map<String, dynamic>> stages;
  const _StageTimeline({required this.stages});

  Widget _dot(Map<String, dynamic> st, int index) {
    final status = (st['status'] ?? '').toString();
    final color = statusColor(status);
    final Widget inner;
    switch (status) {
      case 'COMPLETED':
        inner = const Icon(Icons.check, size: 16, color: Colors.white);
      case 'IN_PROGRESS':
        inner = const Icon(Icons.autorenew, size: 16, color: Colors.white);
      case 'ON_HOLD':
        inner = const Icon(Icons.pause, size: 16, color: Colors.white);
      default:
        inner = Text('${index + 1}',
            style: TextStyle(
                fontSize: 12, fontWeight: FontWeight.bold, color: color));
    }
    final filled = status != 'PENDING';
    return Container(
      width: 28,
      height: 28,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: filled ? color : color.withValues(alpha: .12),
        border: Border.all(color: color, width: 1.5),
      ),
      child: Center(child: inner),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        for (var i = 0; i < stages.length; i++)
          IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                SizedBox(
                  width: 28,
                  child: Column(children: [
                    _dot(stages[i], i),
                    Expanded(
                      child: Container(
                        width: 2,
                        color: i == stages.length - 1
                            ? Colors.transparent
                            : stages[i]['status'] == 'COMPLETED'
                                ? _green
                                : _line,
                      ),
                    ),
                  ]),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Padding(
                    padding: EdgeInsets.only(
                        bottom: i == stages.length - 1 ? 0 : 18),
                    child: _body(stages[i]),
                  ),
                ),
              ],
            ),
          ),
      ],
    );
  }

  Widget _body(Map<String, dynamic> st) {
    final status = (st['status'] ?? '').toString();
    final progress = _n(st['progress_percent']);
    final desc = text(st['description'], '');
    final note = text(st['client_update'], '');
    final dates = [
      if (st['start_date'] != null || st['expected_end_date'] != null)
        '${fmtDate(st['start_date'])} \u2192 ${fmtDate(st['expected_end_date'])}',
      if (st['actual_end_date'] != null)
        'Completed ${fmtDate(st['actual_end_date'])}',
    ].join('   \u2022   ');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(children: [
          Expanded(
            child: Text(text(st['name']),
                style: const TextStyle(
                    fontWeight: FontWeight.w700, color: _ink, fontSize: 14)),
          ),
          StatusChip(status),
        ]),
        if (desc.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 3),
            child: Text(desc,
                style: const TextStyle(color: _muted, fontSize: 12.5)),
          ),
        if (status == 'IN_PROGRESS' || status == 'ON_HOLD')
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Row(children: [
              Expanded(
                child: LinearProgressIndicator(
                  value: progress / 100,
                  minHeight: 6,
                  color: statusColor(status),
                  backgroundColor: const Color(0xFFE2E8F0),
                  borderRadius: BorderRadius.circular(6),
                ),
              ),
              const SizedBox(width: 8),
              Text('$progress%',
                  style: const TextStyle(fontSize: 12, color: _muted)),
            ]),
          ),
        if (dates.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 5),
            child: Text(dates,
                style: const TextStyle(color: _muted, fontSize: 12)),
          ),
        if (note.isNotEmpty)
          Container(
            margin: const EdgeInsets.only(top: 6),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
            decoration: BoxDecoration(
              color: const Color(0xFFF1F5F9),
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(note,
                style: const TextStyle(fontSize: 12.5, color: _ink)),
          ),
      ],
    );
  }
}

/// One milestone line (dashboard panel and project screen).
class _MilestoneRow extends StatelessWidget {
  final Map<String, dynamic> milestone;
  final bool showProject;
  final bool last;
  final VoidCallback? onTap;
  const _MilestoneRow({
    required this.milestone,
    this.showProject = false,
    this.last = false,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final m = milestone;
    final done = m['status'] == 'COMPLETED';
    final overdue = m['is_overdue'] == true;
    final color = done ? _green : overdue ? _red : _blue;
    final stage = text(m['stage_name'], '');
    final when = done
        ? 'Done ${fmtDate(m['completed_date'])}'
        : m['target_date'] == null
            ? 'No date yet'
            : '${overdue ? 'Overdue' : 'Target'} ${fmtDate(m['target_date'])}';
    return Column(children: [
      ListTile(
        onTap: onTap,
        contentPadding: EdgeInsets.zero,
        dense: true,
        leading: Container(
          width: 34,
          height: 34,
          decoration: BoxDecoration(
            color: color.withValues(alpha: .10),
            borderRadius: BorderRadius.circular(10),
          ),
          child: Icon(done ? Icons.flag_circle : Icons.flag_outlined,
              size: 18, color: color),
        ),
        title: Text(text(m['title']),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(
                fontSize: 13, fontWeight: FontWeight.w700, color: _ink)),
        subtitle: Text(
          [
            if (showProject) text(m['project_name'], ''),
            when,
            if (stage.isNotEmpty) stage,
          ].where((x) => x.isNotEmpty).join('  \u2022  '),
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: TextStyle(fontSize: 11, color: overdue && !done ? _red : _muted),
        ),
        trailing: StatusChip((m['status'] ?? '').toString()),
      ),
      if (!last) const Divider(height: 1),
    ]);
  }
}
