import 'package:flutter/material.dart';

import 'expenses/expense_approvals.dart';
import 'expenses/expense_common.dart';
import 'expenses/expense_dashboard.dart';
import 'expenses/expense_documents.dart';
import 'expenses/expense_list.dart';
import 'expenses/expense_reports.dart';
import 'expenses/expense_settings.dart';

// Public API kept stable: employee_expenses_tab.dart and others import these
// names from here.
export 'expenses/expense_common.dart'
    show ExpCat, expenseCats, catOf, paymentOpts, fmtMoney, fmtCompact, fmtDate;
export 'expenses/expense_list.dart' show showExpenseForm;

/// Admin expense module: Dashboard | All Expenses | Approvals | Documents | Reports.
/// Category, budget, recurring and audit management live behind the gear icon
/// (Expense settings), so the tab bar stays short.
class ExpensesTab extends StatefulWidget {
  const ExpensesTab({super.key});

  @override
  State<ExpensesTab> createState() => _ExpensesTabState();
}

class _ExpensesTabState extends State<ExpensesTab> with SingleTickerProviderStateMixin {
  late final TabController _tabs = TabController(length: 5, vsync: this);

  /// Bumped whenever data changes so every tab reloads.
  final ValueNotifier<int> _tick = ValueNotifier<int>(0);

  /// Lets the dashboard open All Expenses with a filter applied.
  final ValueNotifier<Map<String, String>?> _externalFilters = ValueNotifier<Map<String, String>?>(null);

  @override
  void dispose() {
    _tabs.dispose();
    _tick.dispose();
    _externalFilters.dispose();
    super.dispose();
  }

  void _changed() => _tick.value++;

  void _goTo(int tab, {Map<String, String>? filters}) {
    if (filters != null) _externalFilters.value = filters;
    _tabs.animateTo(tab);
  }

  Future<void> _openSettings(int tab) async {
    await Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => ExpenseSettingsScreen(initialTab: tab, onChanged: _changed),
    ));
    _changed(); // categories/budgets/recurring may have changed
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: kPage,
      appBar: AppBar(
        backgroundColor: Colors.white,
        foregroundColor: kInk,
        elevation: 0,
        scrolledUnderElevation: 0,
        toolbarHeight: 52,
        title: const Text('Expenses', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 20)),
        actions: [
          IconButton(
            tooltip: 'Expense settings',
            onPressed: () => _openSettings(0),
            icon: const Icon(Icons.tune_rounded),
          ),
        ],
        bottom: TabBar(
          controller: _tabs,
          isScrollable: true,
          tabAlignment: TabAlignment.start,
          labelColor: kAccent,
          unselectedLabelColor: kMuted,
          indicatorColor: kAccent,
          labelStyle: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5),
          tabs: const [
            Tab(text: 'Dashboard'),
            Tab(text: 'All Expenses'),
            Tab(text: 'Approvals'),
            Tab(text: 'Documents'),
            Tab(text: 'Reports'),
          ],
        ),
      ),
      body: TabBarView(
        controller: _tabs,
        children: [
          ExpenseDashboard(refreshSignal: _tick, onGoTo: _goTo, onOpenSettings: _openSettings),
          ExpenseListView(onChanged: _changed, externalFilters: _externalFilters),
          ExpenseApprovals(refreshSignal: _tick, onChanged: _changed),
          ExpenseDocuments(refreshSignal: _tick, onChanged: _changed),
          const ExpenseReports(),
        ],
      ),
    );
  }
}
