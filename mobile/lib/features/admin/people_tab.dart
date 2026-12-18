import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/session.dart';
import '../../shared/ui.dart';
import 'client_detail.dart';
// import 'attendance_manage.dart'; // Attendance tab hidden

class PeopleTab extends StatelessWidget {
  final Session session;
  const PeopleTab({super.key, required this.session});

  @override
  Widget build(BuildContext context) {
    final tabs = <(String, Widget)>[
      ('Employees', _EmployeesList(session: session)),
      if (session.can('manage_clients')) ('Clients', const _ClientsList()),
      // Attendance tab (hidden)
      // if (session.can('manage_attendance'))
      //   ('Attendance',
      //       AttendanceManageView(showTimeEntries: session.isSuperAdmin)),
    ];

    if (tabs.length == 1) return tabs.first.$2;

    return DefaultTabController(
      length: tabs.length,
      child: Column(
        children: [
          TabBar(tabs: [for (final t in tabs) Tab(text: t.$1)]),
          Expanded(child: TabBarView(children: [for (final t in tabs) t.$2])),
        ],
      ),
    );
  }
}

const List<Opt> roleOpts = [
  Opt('EMPLOYEE', 'Employee'),
  Opt('MANAGER', 'Manager'),
  Opt('HR', 'HR'),
  Opt('SUPER_ADMIN', 'Super Admin'),
];

// ------------------------------------------------------------- employees

class _EmployeesList extends StatefulWidget {
  final Session session;
  const _EmployeesList({required this.session});

  @override
  State<_EmployeesList> createState() => _EmployeesListState();
}

class _EmployeesListState extends State<_EmployeesList>
    with LivePolling<_EmployeesList>, AutomaticKeepAliveClientMixin {
  List<Map<String, dynamic>> employees = [];
  String? error;
  bool loaded = false;

  @override
  bool get wantKeepAlive => true;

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
      final data = await Api.instance.get('/api/auth/employees/');
      if (!mounted) return;
      setState(() {
        employees = asMapList(data);
        error = null;
        loaded = true;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  static const _defaultDepartments = [
    'Development', 'Design', 'Marketing', 'Sales', 'HR', 'Accounts',
  ];
  static const _defaultDesignations = [
    'Developer', 'Designer', 'Team Lead', 'Manager', 'Intern',
  ];

  /// Dropdown options = defaults + every value already used by an employee.
  /// Anything the admin adds via "+ Add new" is saved on the employee, so it
  /// shows up here automatically next time.
  List<Opt> _optionsFor(String key, List<String> defaults) {
    final set = <String>{...defaults};
    for (final e in employees) {
      final v = (e[key] ?? '').toString().trim();
      if (v.isNotEmpty) set.add(v);
    }
    final list = set.toList()
      ..sort((a, b) => a.toLowerCase().compareTo(b.toLowerCase()));
    return [for (final v in list) Opt(v, v)];
  }

  dynamic _nz(dynamic v) => (v == null || v.toString().trim().isEmpty) ? null : v;

  Future<void> _add() async {
    final saved = await showSubmitForm(
      context,
      title: 'New account',
      fields: [
        const FDef('username', 'Username', required: true),
        const FDef('email', 'Email', type: FType.email, required: true),
        const FDef('password', 'Password (min 8)',
            type: FType.password, required: true),
        const FDef('employee_id', 'Employee ID', required: true),
        const FDef('phone', 'Phone'),
        const FDef('role', 'Role',
            type: FType.select,
            required: true,
            initial: 'EMPLOYEE',
            options: roleOpts),
        FDef('department', 'Department',
            type: FType.select,
            allowAdd: true,
            options: _optionsFor('department', _defaultDepartments)),
        FDef('designation', 'Designation',
            type: FType.select,
            allowAdd: true,
            options: _optionsFor('designation', _defaultDesignations)),
        const FDef('work_mode', 'Work mode',
            type: FType.select,
            required: true,
            initial: 'HYBRID',
            options: [
              Opt('OFFICE', 'Office'),
              Opt('REMOTE', 'Remote'),
              Opt('HYBRID', 'Hybrid'),
            ]),
      ],
      submit: (values) =>
          Api.instance.post('/api/auth/register/', cleanPayload(values)),
    );
    if (saved) {
      if (mounted) snack(context, 'Account created.', error: false);
      refresh();
    }
  }

  Future<void> _edit(Map<String, dynamic> e) async {
    final saved = await showSubmitForm(
      context,
      title: 'Edit ${e['username']}',
      fields: [
        FDef('email', 'Email',
            type: FType.email, required: true, initial: e['email']),
        FDef('employee_id', 'Employee ID',
            required: true, initial: e['employee_id']),
        FDef('phone', 'Phone', initial: e['phone']),
        if (widget.session.can('manage_accounts'))
          FDef('role', 'Role',
              type: FType.select,
              required: true,
              initial: e['role'],
              options: roleOpts),
        FDef('department', 'Department',
            type: FType.select,
            allowAdd: true,
            initial: _nz(e['department']),
            options: _optionsFor('department', _defaultDepartments)),
        FDef('designation', 'Designation',
            type: FType.select,
            allowAdd: true,
            initial: _nz(e['designation']),
            options: _optionsFor('designation', _defaultDesignations)),
        FDef('work_mode', 'Work mode',
            type: FType.select,
            required: true,
            initial: (e['work_mode'] ?? '').toString().isEmpty
                ? 'HYBRID'
                : e['work_mode'],
            options: const [
              Opt('OFFICE', 'Office'),
              Opt('REMOTE', 'Remote'),
              Opt('HYBRID', 'Hybrid'),
            ]),
      ],
      submit: (values) => Api.instance.patch(
        '/api/auth/employees/${e['id']}/',
        cleanPayload(values, text: {'phone', 'department', 'designation'}),
      ),
    );
    if (saved) refresh();
  }

  Future<void> _resetPassword(Map<String, dynamic> e) async {
    final values = await showFormDialog(
      context,
      title: 'Reset password: ${e['username']}',
      fields: const [
        FDef('password', 'New password (min 8)',
            type: FType.password, required: true),
      ],
    );
    if (values == null || !mounted) return;
    final ok = await guarded(
      context,
      () => Api.instance.patch(
          '/api/auth/employees/${e['id']}/', {'password': values['password']}),
    );
    if (ok && mounted) snack(context, 'Password maathiyaachu.', error: false);
  }

  Future<void> _toggleActive(Map<String, dynamic> e) async {
    final active = e['is_active'] != false;
    if (active &&
        !await confirm(context, 'Deactivate',
            '${e['username']} login panna mudiyaadhu. Data appadiye irukkum. Continue?')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(context,
        () => Api.instance.patch('/api/auth/employees/${e['id']}/', {'is_active': !active}))) {
      refresh();
    }
  }

  Future<void> _delete(Map<String, dynamic> e) async {
    final ok = await confirm(
      context,
      'Delete employee',
      '${e['username']} permanent-a delete aagum. Avanga attendance and time log-um poidum. '
          'Tasks "Unassigned" aagum. (Login block mattum venumna Deactivate use pannunga.)',
    );
    if (!ok || !mounted) return;
    if (await guarded(context, () => Api.instance.delete('/api/auth/employees/${e['id']}/'))) {
      refresh();
    }
  }

  /// Super Admin edits anyone; HR only plain employees; others nobody.
  bool _canEdit(Map<String, dynamic> e) {
    final s = widget.session;
    if (s.can('manage_accounts')) return true;
    return s.can('manage_employees') && e['role'] == 'EMPLOYEE';
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    if (!loaded && error == null) {
      return const Center(child: CircularProgressIndicator());
    }
    return Scaffold(
      floatingActionButton: widget.session.can('manage_accounts')
          ? FloatingActionButton.extended(
              onPressed: _add,
              icon: const Icon(Icons.person_add),
              label: const Text('Account'),
            )
          : null,
      body: RefreshIndicator(
        onRefresh: refresh,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 90),
          children: [
            if (error != null) ErrorBanner(error!),
            for (final e in employees)
              Card(
                child: ListTile(
                  onTap: _canEdit(e) ? () => _edit(e) : null,
                  leading: CircleAvatar(
                    backgroundColor:
                        e['is_active'] == false ? Colors.grey.shade300 : null,
                    child: Text(e['username'].toString().substring(0, 1).toUpperCase()),
                  ),
                  title: Text('${e['username']}'
                      '${e['employee_id'].toString().isEmpty ? '' : '  (${e['employee_id']})'}'),
                  subtitle: Text([
                    if (e['is_active'] == false) 'INACTIVE',
                    e['designation'],
                    e['department'],
                    e['work_mode'],
                  ].where((x) => x != null && x.toString().isNotEmpty).join('  •  ')),
                  trailing: !_canEdit(e)
                      ? Chip(label: Text(pretty(e['role'].toString())))
                      : PopupMenuButton<String>(
                          onSelected: (v) {
                            switch (v) {
                              case 'edit':
                                _edit(e);
                              case 'password':
                                _resetPassword(e);
                              case 'toggle':
                                _toggleActive(e);
                              case 'delete':
                                _delete(e);
                            }
                          },
                          itemBuilder: (_) => [
                            PopupMenuItem(
                                enabled: false,
                                child: Text(pretty(e['role'].toString()))),
                            const PopupMenuItem(
                                value: 'edit', child: Text('Edit')),
                            const PopupMenuItem(
                                value: 'password',
                                child: Text('Reset password')),
                            PopupMenuItem(
                                value: 'toggle',
                                child: Text(e['is_active'] == false
                                    ? 'Activate'
                                    : 'Deactivate')),
                            if (widget.session.can('manage_accounts'))
                              const PopupMenuItem(
                                  value: 'delete', child: Text('Delete')),
                          ],
                        ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

// --------------------------------------------------------------- clients

class _ClientsList extends StatefulWidget {
  const _ClientsList();

  @override
  State<_ClientsList> createState() => _ClientsListState();
}

class _ClientsListState extends State<_ClientsList>
    with LivePolling<_ClientsList>, AutomaticKeepAliveClientMixin {
  List<Map<String, dynamic>> clients = [];
  String? error;
  bool loaded = false;

  @override
  bool get wantKeepAlive => true;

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
      final data = await Api.instance.get('/api/clients/');
      if (!mounted) return;
      setState(() {
        clients = asMapList(data);
        error = null;
        loaded = true;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  /// New client = company details + (optional) login, in one form, like a
  /// staff account. Edit = company details only (logins are managed per login).
  Future<void> _openForm([Map<String, dynamic>? c]) async {
    int? createdId; // set once the company exists, so a retry never duplicates it
    final saved = await showSubmitForm(
      context,
      title: c == null ? 'New client' : 'Edit client',
      fields: [
        FDef('company_name', 'Company name',
            required: true, initial: c?['company_name']),
        FDef('contact_person', 'Contact person', initial: c?['contact_person']),
        FDef('email', 'Email', type: FType.email, initial: c?['email']),
        FDef('phone', 'Phone', initial: c?['phone']),
        FDef('website', 'Website (https://...)', initial: c?['website']),
        FDef('address', 'Address', type: FType.multiline, initial: c?['address']),
        FDef('notes', 'Notes', type: FType.multiline, initial: c?['notes']),
        if (c == null) ...const [
          FDef('login_username', 'Login username (client sign-in)'),
          FDef('login_password', 'Login password (min 8)',
              type: FType.password),
        ],
      ],
      submit: (values) async {
        final loginUser = (values['login_username'] ?? '').toString().trim();
        final loginPass = (values['login_password'] ?? '').toString();
        if (c == null && loginUser.isNotEmpty && loginPass.length < 8) {
          throw ApiException('Login password minimum 8 characters venum.');
        }
        final body = cleanPayload(
          Map<String, dynamic>.of(values)
            ..remove('login_username')
            ..remove('login_password'),
          text: {'contact_person', 'email', 'phone', 'website', 'address', 'notes'},
        );
        if (c != null) {
          return Api.instance.patch('/api/clients/${c['id']}/', body);
        }
        if (createdId == null) {
          final res = asMap(await Api.instance.post('/api/clients/', body));
          createdId = res['id'] as int?;
        }
        if (loginUser.isNotEmpty && createdId != null) {
          try {
            await Api.instance.post('/api/clients/$createdId/logins/', {
              'username': loginUser,
              'password': loginPass,
            });
          } on ApiException catch (e) {
            // The company is saved already; fix the login and press save again.
            throw ApiException(
                'Client create aachu, aana login failed: ${e.message}');
          }
        }
      },
    );
    if (saved) {
      if (c == null && mounted) {
        snack(context, 'Client created.', error: false);
      }
      refresh();
    } else if (createdId != null) {
      refresh(); // dialog was cancelled after the company was already created
    }
  }

  Future<void> _addLogin(Map<String, dynamic> c) async {
    final saved = await showSubmitForm(
      context,
      title: 'Login for ${c['company_name']}',
      fields: const [
        FDef('username', 'Username', required: true),
        FDef('password', 'Password (min 8)',
            type: FType.password, required: true),
        FDef('email', 'Email (optional)', type: FType.email),
      ],
      submit: (v) =>
          Api.instance.post('/api/clients/${c['id']}/logins/', cleanPayload(v)),
    );
    if (saved) {
      if (mounted) {
        snack(context, 'Login created. Username, password-a client-kitta kudunga.',
            error: false);
      }
      refresh();
    }
  }

  Future<void> _openDetail(Map<String, dynamic> c) async {
    await Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => ClientDetailScreen(clientId: c['id'] as int),
    ));
    if (mounted) refresh();
  }

  Future<void> _delete(Map<String, dynamic> c) async {
    if (!await confirm(context, 'Delete client',
        '"${c['company_name']}" delete pannanuma? Projects delete aagaadhu, client link mattum remove aagum.')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(context, () => Api.instance.delete('/api/clients/${c['id']}/'))) {
      refresh();
    }
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    if (!loaded && error == null) {
      return const Center(child: CircularProgressIndicator());
    }
    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _openForm(),
        icon: const Icon(Icons.add_business),
        label: const Text('Client'),
      ),
      body: RefreshIndicator(
        onRefresh: refresh,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 90),
          children: [
            if (error != null) ErrorBanner(error!),
            if (clients.isEmpty) const EmptyState('Clients illa.'),
            for (final c in clients)
              Card(
                child: ListTile(
                  onTap: () => _openDetail(c),
                  leading: CircleAvatar(
                    backgroundColor:
                        c['is_active'] == false ? Colors.grey.shade300 : null,
                    child: const Icon(Icons.business),
                  ),
                  title: Text(c['company_name'].toString()),
                  subtitle: Text([
                    if (c['is_active'] == false) 'INACTIVE',
                    c['contact_person'],
                    c['phone'],
                    (c['logins_count'] ?? 0) == 0
                        ? 'No login'
                        : '${c['logins_count']} login${c['logins_count'] == 1 ? '' : 's'}',
                  ].where((x) => x != null && x.toString().isNotEmpty).join('  •  ')),
                  trailing: PopupMenuButton<String>(
                    onSelected: (v) {
                      switch (v) {
                        case 'edit':
                          _openForm(c);
                        case 'login':
                          _addLogin(c);
                        case 'manage':
                          _openDetail(c);
                        case 'delete':
                          _delete(c);
                      }
                    },
                    itemBuilder: (_) => const [
                      PopupMenuItem(value: 'edit', child: Text('Edit')),
                      PopupMenuItem(value: 'login', child: Text('Add login')),
                      PopupMenuItem(
                          value: 'manage',
                          child: Text('Logins / password reset')),
                      PopupMenuItem(value: 'delete', child: Text('Delete')),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
