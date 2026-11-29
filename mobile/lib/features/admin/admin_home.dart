import 'package:flutter/material.dart';

import '../../core/session.dart';
import '../../shared/ui.dart';
import '../employee/employee_home.dart';
import '../employee/employee_notifications.dart';
import 'dashboard_tab.dart';
import 'expenses_tab.dart';
import 'leads_tab.dart';
import 'people_tab.dart';
import 'projects_tab.dart';
import 'reports_tab.dart';
import 'tasks_tab.dart';

class _TabDef {
  final String label;
  final IconData icon;
  final Color color;
  final Widget Function() build;
  const _TabDef(this.label, this.icon, this.color, this.build);
}

/// Management app for Super Admin, HR and Manager.
/// Which tabs (and which buttons inside them) show up depends on
/// `session.can(...)`, i.e. on what the server allows that role to do.
class AdminHome extends StatefulWidget {
  final Session session;
  const AdminHome({super.key, required this.session});

  @override
  State<AdminHome> createState() => _AdminHomeState();
}

class _AdminHomeState extends State<AdminHome> {
  int _index = 0;

  List<_TabDef> _tabs() {
    final s = widget.session;
    return [
      if (s.can('view_dashboard'))
        _TabDef('Dashboard', Icons.dashboard_rounded, const Color(0xFF4F46E5), () => const DashboardTab()),
      if (s.can('manage_work')) ...[
        _TabDef('Projects', Icons.folder_rounded, const Color(0xFF2563EB), () => const ProjectsTab()),
        _TabDef('Tasks', Icons.task_alt_rounded, const Color(0xFF0D9488), () => const TasksTab()),
      ],
      if (s.role == 'SUPER_ADMIN' || s.role == 'HR' || s.role == 'MANAGER')
        _TabDef('Leads', Icons.contact_phone_rounded, const Color(0xFF0EA5E9),
            () => LeadsTab(session: s)),
      if (s.can('manage_expenses'))
        _TabDef('Expenses', Icons.receipt_long_rounded,
            const Color(0xFFF97316), () => const ExpensesTab()),
      if (s.can('view_employees'))
        _TabDef(s.can('manage_accounts') || s.can('manage_employees') ? 'People' : 'Team',
            Icons.people_alt_rounded, const Color(0xFFDB2777),
            () => PeopleTab(session: s)),
      if (s.can('view_attendance_report') || s.can('view_work_reports'))
        _TabDef('Reports', Icons.bar_chart_rounded, const Color(0xFF7C3AED), () => ReportsTab(session: s)),
      // HR and managers also work: attendance, timer and their own tasks.
      if (!s.isSuperAdmin)
        _TabDef('My Day', Icons.today_rounded, const Color(0xFF16A34A), () => const MyDayView()),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final tabs = _tabs();
    if (tabs.isEmpty) return const Scaffold(body: Center(child: Text('No modules available')));
    if (_index >= tabs.length) _index = 0;
    final wide = MediaQuery.sizeOf(context).width >= 1000;
    final content = KeyedSubtree(
      key: ValueKey(tabs[_index].label),
      child: tabs[_index].build(),
    );
    return Scaffold(
      appBar: gradientAppBar(
        color: const Color(0xFF244A83),
        title: Text(tabs[_index].label),
        actions: [
          if (wide) Center(child: Padding(
            padding: const EdgeInsets.only(right: 12),
            child: Text('${widget.session.username} • ${widget.session.roleLabel}',
                style: const TextStyle(fontSize: 13, color: Colors.white)),
          )),
          const NotificationBell(),
          IconButton(
            tooltip: 'Logout', icon: const Icon(Icons.logout),
            onPressed: () async {
              if (await confirm(context, 'Logout', 'Logout pannanuma?')) widget.session.logout();
            },
          ),
        ],
      ),
      body: wide
          ? Row(children: [
              Container(
                width: 224,
                decoration: const BoxDecoration(color: Colors.white, border: Border(right: BorderSide(color: Color(0xFFE8EDF4)))),
                child: Column(children: [
                  const Padding(padding: EdgeInsets.fromLTRB(18, 20, 18, 14), child: Row(children: [Icon(Icons.business_center_rounded, color: Color(0xFF356AE6)), SizedBox(width: 9), Text('OfficeTracker', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800, color: Color(0xFF172B4D)))])),
                  const Divider(height: 1),
                  Expanded(child: ListView(padding: const EdgeInsets.symmetric(vertical: 10), children: [
                    for (var i = 0; i < tabs.length; i++)
                      Padding(padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3), child: ListTile(
                        selected: _index == i,
                        selectedTileColor: const Color(0xFFEAF1FF),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                        leading: Icon(tabs[i].icon, color: _index == i ? const Color(0xFF356AE6) : const Color(0xFF718096)),
                        title: Text(tabs[i].label, style: TextStyle(fontSize: 13, fontWeight: _index == i ? FontWeight.w700 : FontWeight.w500, color: _index == i ? const Color(0xFF244A83) : const Color(0xFF526176))),
                        onTap: () => setState(() => _index = i),
                      )),
                  ])),
                  Padding(padding: const EdgeInsets.all(14), child: Row(children: [const CircleAvatar(radius: 16, child: Icon(Icons.person_outline, size: 18)), const SizedBox(width: 9), Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(widget.session.username, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700)), Text(widget.session.roleLabel, style: const TextStyle(fontSize: 11, color: Color(0xFF718096)))]))])),
                ]),
              ),
              Expanded(child: ColoredBox(color: const Color(0xFFF6F8FC), child: content)),
            ])
          : content,
      bottomNavigationBar: !wide && tabs.length > 1
          ? NavigationBar(
              selectedIndex: _index,
              labelBehavior: tabs.length > 5 ? NavigationDestinationLabelBehavior.onlyShowSelected : NavigationDestinationLabelBehavior.alwaysShow,
              onDestinationSelected: (i) => setState(() => _index = i),
              indicatorColor: const Color(0xFF356AE6).withValues(alpha: 0.14),
              destinations: [for (final t in tabs) NavigationDestination(icon: Icon(t.icon), selectedIcon: Icon(t.icon, color: const Color(0xFF356AE6)), label: t.label)],
            )
          : null,
    );
  }
}
