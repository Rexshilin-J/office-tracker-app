import 'package:flutter/material.dart';

import '../../../core/api.dart';
import '../../../shared/ui.dart';
import 'expense_common.dart';

/// Compact finance dashboard: 4 KPIs, alerts, monthly chart, category analytics
/// and project-wise spend vs budget. Every number appears exactly once.
class ExpenseDashboard extends StatefulWidget {
  final ValueNotifier<int> refreshSignal;
  final void Function(int tab, {Map<String, String>? filters}) onGoTo;
  final void Function(int settingsTab) onOpenSettings;
  const ExpenseDashboard({
    super.key,
    required this.refreshSignal,
    required this.onGoTo,
    required this.onOpenSettings,
  });

  @override
  State<ExpenseDashboard> createState() => _ExpenseDashboardState();
}

class _ExpenseDashboardState extends State<ExpenseDashboard> with AutomaticKeepAliveClientMixin {
  Map<String, dynamic> s = {};
  Map<String, dynamic> alerts = {};
  bool loading = true;
  String? error;
  bool monthOnly = true;
  bool _ranRecurring = false;
  bool _choseScope = false;

  @override
  bool get wantKeepAlive => true;

  @override
  void initState() {
    super.initState();
    widget.refreshSignal.addListener(_load);
    _load();
  }

  @override
  void dispose() {
    widget.refreshSignal.removeListener(_load);
    super.dispose();
  }

  Future<void> _load() async {
    try {
      // Recurring expenses that fell due are created once, on first open
      // (the server makes this idempotent).
      if (!_ranRecurring) {
        _ranRecurring = true;
        try {
          final r = asMap(await Api.instance.post('/api/expenses/recurring/run/'));
          final n = (r['created'] as num?)?.toInt() ?? 0;
          if (n > 0 && mounted) snack(context, '$n recurring expense${n == 1 ? '' : 's'} added.', error: false);
        } on ApiException {
          // not critical for showing the dashboard
        }
      }
      final r = await Future.wait<dynamic>([
        Api.instance.get('/api/expenses/summary/'),
        Api.instance.get('/api/expenses/alerts/'),
        ExpenseMeta.instance.load(force: true),
      ]);
      if (!mounted) return;
      setState(() {
        s = asMap(r[0]);
        alerts = asMap(r[1]);
        loading = false;
        error = null;
        if (!_choseScope) {
          // An empty current month looks broken - start on "All" instead.
          monthOnly = asMapList(s['by_category_month']).isNotEmpty;
          _choseScope = true;
        }
      });
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          error = e.message;
          loading = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    if (loading) return const LoadingView();
    if (error != null && s.isEmpty) return ErrorView(error!, onRetry: _load);

    final month = numOf(s['this_month_total']);
    final last = numOf(s['last_month_total']);
    final delta = last > 0 ? (month - last) / last * 100 : null;
    final pendingCount = (s['pending_claims_count'] as num?)?.toInt() ?? 0;
    final missing = (s['missing_invoice_count'] as num?)?.toInt() ?? 0;
    final budgetAlerts = (s['budget_alert_count'] as num?)?.toInt() ?? 0;

    final kpis = AdaptiveGrid(minTileWidth: 168, children: [
      Kpi(
        label: 'This month',
        value: fmtMoney(month),
        hint: month == 0 && last > 0
            ? 'Nothing yet • last month ${fmtMoney(last)}'
            : delta == null
                ? '${s['this_month_count'] ?? 0} entries'
                : '${delta >= 0 ? '▲' : '▼'} ${delta.abs().toStringAsFixed(0)}% vs last month',
        icon: Icons.account_balance_wallet_outlined,
        color: kAccent,
        onTap: () => widget.onGoTo(1),
      ),
      Kpi(
        label: 'Pending approvals',
        value: '$pendingCount',
        hint: pendingCount == 0 ? 'All caught up' : fmtMoney(numOf(s['pending_approval_amount'])),
        icon: Icons.fact_check_outlined,
        color: pendingCount == 0 ? kOk : kWarn,
        onTap: () => widget.onGoTo(2),
      ),
      Kpi(
        label: 'Missing invoices',
        value: '$missing',
        hint: missing == 0 ? 'All documented' : 'Tap to review',
        icon: Icons.description_outlined,
        color: missing == 0 ? kOk : kBad,
        onTap: () => widget.onGoTo(1, filters: {'missing_invoice': 'true'}),
      ),
      Kpi(
        label: 'Budget alerts',
        value: '$budgetAlerts',
        hint: budgetAlerts == 0 ? 'Within budget' : 'Projects near/over',
        icon: Icons.savings_outlined,
        color: budgetAlerts == 0 ? kOk : kWarn,
        onTap: () => widget.onOpenSettings(1),
      ),
    ]);

    final charts = Column(children: [_monthly(), const SizedBox(height: 12), _categories()]);
    final projects = _projects();

    return Constrained(
      child: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(14, 12, 14, 24),
          children: [
            if (error != null) ErrorBanner(error!),
            kpis,
            ..._attention(),
            const SizedBox(height: 12),
            LayoutBuilder(builder: (context, c) {
              if (c.maxWidth >= 860) {
                return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Expanded(flex: 6, child: charts),
                  const SizedBox(width: 12),
                  Expanded(flex: 5, child: projects),
                ]);
              }
              return Column(children: [charts, const SizedBox(height: 12), projects]);
            }),
          ],
        ),
      ),
    );
  }

  // ------------------------------------------------------------- attention
  List<Widget> _attention() {
    final rows = <Widget>[];
    final budget = asMapList(alerts['budget']);
    final dups = asMapList(alerts['duplicate_invoices']);
    final due = asMapList(alerts['recurring_due']);

    Widget row(IconData icon, Color color, String text, {VoidCallback? onTap, String? action}) => InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Row(children: [
              Icon(icon, size: 17, color: color),
              const SizedBox(width: 10),
              Expanded(child: Text(text, style: const TextStyle(fontSize: 13, color: kInk))),
              if (action != null) Text(action, style: const TextStyle(fontSize: 12, color: kAccent, fontWeight: FontWeight.w700)),
            ]),
          ),
        );

    final missingItems = asMapList(asMap(alerts['missing_invoice'])['items']);
    if (missingItems.isNotEmpty) {
      final oldest = missingItems.map((m) => (m['days_old'] as num?)?.toInt() ?? 0).fold<int>(0, (a, b) => a > b ? a : b);
      rows.add(row(
        Icons.description_outlined,
        kBad,
        '${asMap(alerts['missing_invoice'])['count']} expense(s) have no invoice attached'
        '${oldest > 7 ? ' (oldest $oldest days)' : ''}',
        onTap: () => widget.onGoTo(1, filters: {'missing_invoice': 'true'}),
        action: 'Review',
      ));
    }
    for (final b in budget.take(3)) {
      final over = b['status'] == 'OVER';
      rows.add(row(
        over ? Icons.error_outline_rounded : Icons.warning_amber_rounded,
        over ? kBad : kWarn,
        '${b['project_name']}: ${over ? 'over budget by ${fmtMoney(-numOf(b['remaining']))}' : '${numOf(b['percent']).toStringAsFixed(0)}% of budget used'}',
        onTap: () => widget.onOpenSettings(1),
        action: 'Budget',
      ));
    }
    if (dups.isNotEmpty) {
      rows.add(row(Icons.copy_all_outlined, kWarn,
          '${dups.length} invoice number${dups.length == 1 ? '' : 's'} recorded more than once'));
    }
    if (due.isNotEmpty) {
      rows.add(row(Icons.repeat_rounded, kMuted, '${due.length} recurring expense${due.length == 1 ? '' : 's'} due this week',
          onTap: () => widget.onOpenSettings(2), action: 'Manage'));
    }
    if (rows.isEmpty) return const [];
    return [
      const SizedBox(height: 12),
      Panel(
        title: 'Needs attention',
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 8),
        child: Column(children: rows),
      ),
    ];
  }

  // --------------------------------------------------------------- monthly
  Widget _monthly() {
    final monthly = asMapList(s['monthly']);
    final maxV = monthly.map((m) => numOf(m['total'])).fold<double>(0, (a, b) => a > b ? a : b);
    return Panel(
      title: 'Monthly spending',
      trailing: Text('All time ${fmtMoney(numOf(s['total']))}', style: const TextStyle(fontSize: 12, color: kMuted)),
      child: monthly.isEmpty || maxV <= 0
          ? const EmptyView(icon: Icons.bar_chart_rounded, title: 'No spending yet', hint: 'Add expenses to see the monthly trend.')
          : SizedBox(
              height: 150,
              child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                for (var i = 0; i < monthly.length; i++)
                  Expanded(
                    child: Builder(builder: (_) {
                      final v = numOf(monthly[i]['total']);
                      final isLast = i == monthly.length - 1;
                      final h = (v / maxV * 96).clamp(3.0, 96.0);
                      final m = int.tryParse('${monthly[i]['month']}'.substring(5, 7)) ?? 1;
                      return Tooltip(
                        message: '${kMonths[m - 1]}: ${fmtMoney(v)}',
                        child: Column(mainAxisAlignment: MainAxisAlignment.end, children: [
                          Text(v > 0 ? fmtCompact(v) : '', style: const TextStyle(fontSize: 10, color: kMuted)),
                          const SizedBox(height: 4),
                          Container(
                            height: h,
                            margin: const EdgeInsets.symmetric(horizontal: 7),
                            decoration: BoxDecoration(
                              borderRadius: BorderRadius.circular(6),
                              color: (isLast || v == maxV) ? kAccent : kAccent.withValues(alpha: 0.28),
                            ),
                          ),
                          const SizedBox(height: 6),
                          Text(kMonths[m - 1],
                              style: TextStyle(fontSize: 11.5, fontWeight: isLast ? FontWeight.w800 : FontWeight.w400, color: kInk)),
                        ]),
                      );
                    }),
                  ),
              ]),
            ),
    );
  }

  // ------------------------------------------------------------ categories
  Widget _categories() {
    final rows = asMapList(s[monthOnly ? 'by_category_month' : 'by_category']);
    final total = rows.fold<double>(0, (a, r) => a + numOf(r['total']));
    return Panel(
      title: 'Spending by category',
      trailing: SegmentedButton<bool>(
        showSelectedIcon: false,
        style: const ButtonStyle(visualDensity: VisualDensity.compact, tapTargetSize: MaterialTapTargetSize.shrinkWrap),
        segments: const [ButtonSegment(value: true, label: Text('Month')), ButtonSegment(value: false, label: Text('All'))],
        selected: {monthOnly},
        onSelectionChanged: (v) => setState(() {
          monthOnly = v.first;
          _choseScope = true;
        }),
      ),
      child: rows.isEmpty || total <= 0
          ? const Padding(padding: EdgeInsets.symmetric(vertical: 14), child: Text('No spending in this period.', style: TextStyle(color: kMuted)))
          : Column(children: [
              for (final r in rows.take(7))
                InkWell(
                  onTap: () => widget.onGoTo(1, filters: {'category': '${r['category']}'}),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 5),
                    child: Column(children: [
                      Row(children: [
                        Container(width: 9, height: 9, decoration: BoxDecoration(color: catOf('${r['category']}').color, shape: BoxShape.circle)),
                        const SizedBox(width: 8),
                        Expanded(child: Text('${r['label'] ?? catOf('${r['category']}').label}', style: const TextStyle(fontSize: 13, color: kInk))),
                        Text('${(numOf(r['total']) / total * 100).round()}%', style: const TextStyle(fontSize: 12, color: kMuted)),
                        const SizedBox(width: 10),
                        SizedBox(
                          width: 84,
                          child: Text(fmtMoney(numOf(r['total'])), textAlign: TextAlign.right, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13)),
                        ),
                      ]),
                      const SizedBox(height: 4),
                      ClipRRect(
                        borderRadius: BorderRadius.circular(4),
                        child: LinearProgressIndicator(
                          value: (numOf(r['total']) / total).clamp(0.0, 1.0),
                          minHeight: 5,
                          backgroundColor: const Color(0xFFEEF2F7),
                          valueColor: AlwaysStoppedAnimation(catOf('${r['category']}').color),
                        ),
                      ),
                    ]),
                  ),
                ),
            ]),
    );
  }

  // -------------------------------------------------------------- projects
  Widget _projects() {
    final rows = asMapList(s['by_project']);
    return Panel(
      title: 'Project-wise expenses',
      trailing: TextButton(
        style: TextButton.styleFrom(visualDensity: VisualDensity.compact),
        onPressed: () => widget.onOpenSettings(1),
        child: const Text('Budgets'),
      ),
      child: rows.isEmpty
          ? const Padding(
              padding: EdgeInsets.symmetric(vertical: 14),
              child: Text('Tag expenses with a project to see spend per project.', style: TextStyle(color: kMuted)),
            )
          : Column(children: [
              for (final r in rows.take(8)) _projectRow(r),
            ]),
    );
  }

  Widget _projectRow(Map<String, dynamic> r) {
    final status = '${r['status']}';
    final color = status == 'OVER' ? kBad : status == 'WARNING' ? kWarn : status == 'OK' ? kOk : kMuted;
    final budget = r['budget'];
    final pct = numOf(r['percent']);
    return InkWell(
      onTap: () => widget.onGoTo(1, filters: {'project': '${r['project']}'}),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 7),
        child: Column(children: [
          Row(children: [
            Expanded(child: Text('${r['project_name']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13, color: kInk))),
            if (status == 'OVER') const Pill('Over budget', kBad) else if (status == 'WARNING') const Pill('Near limit', kWarn),
          ]),
          const SizedBox(height: 3),
          Row(children: [
            Text(fmtMoney(numOf(r['spent'])), style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13)),
            Text(budget == null ? '  •  no budget set' : '  of ${fmtMoney(numOf(budget))}  •  ${pct.toStringAsFixed(0)}%',
                style: const TextStyle(fontSize: 12, color: kMuted)),
          ]),
          if (budget != null) ...[
            const SizedBox(height: 5),
            ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: LinearProgressIndicator(
                value: (pct / 100).clamp(0.0, 1.0),
                minHeight: 6,
                backgroundColor: const Color(0xFFEEF2F7),
                valueColor: AlwaysStoppedAnimation(color),
              ),
            ),
          ],
        ]),
      ),
    );
  }
}
