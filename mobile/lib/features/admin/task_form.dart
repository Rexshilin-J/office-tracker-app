import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../shared/ui.dart';

/// Who can be assigned in [project]: its team + manager.
/// A Manager only gets his staff (role Employee) - not other managers or
/// himself. Super Admin still sees the managers too.
/// With no project given, everyone allowed is offered.
List<Opt> assigneeOpts(
  Map<String, dynamic>? project,
  List<Map<String, dynamic>> employees,
) {
  final people = Api.instance.role == 'MANAGER'
      ? employees.where((e) => e['role'] == 'EMPLOYEE').toList()
      : employees;
  final all = employeeOpts(people);
  if (project == null) return all;
  final ids = <dynamic>{
    ...(project['team_members'] as List),
    if (project['project_manager'] != null) project['project_manager'],
  };
  return all.where((o) => ids.contains(o.value)).toList();
}

// Used only if the server's option list cannot be loaded.
const List<String> _fallbackTitles = [
  'Feature',
  'Bug',
  'Improvement',
  'Testing',
  'Design',
  'Support',
  'Documentation',
];
const List<String> _fallbackSubs = [
  'Frontend',
  'Backend',
  'UI / UX',
  'API',
  'Database',
];

/// Title / Sub dropdown lists shared by everyone (new ones typed in the form
/// are added on the server when the task is saved).
Future<Map<String, List<String>>> _loadTaskOptions() async {
  List<String> names(dynamic v, List<String> fallback) {
    final list = v is List ? v.map((e) => e.toString()).toList() : <String>[];
    return list.isEmpty ? fallback : list;
  }

  try {
    final data = asMap(await Api.instance.get('/api/tasks/options/'));
    return {
      'titles': names(data['titles'], _fallbackTitles),
      'subs': names(data['subs'], _fallbackSubs),
    };
  } on ApiException {
    return {'titles': _fallbackTitles, 'subs': _fallbackSubs};
  }
}

/// The list entry that matches [current] ignoring case, else [current] itself
/// (so an old free-text title stays selectable when editing).
String? _pick(List<String> names, dynamic current) {
  final c = (current ?? '').toString().trim();
  if (c.isEmpty) return null;
  for (final n in names) {
    if (n.toLowerCase() == c.toLowerCase()) return n;
  }
  return c;
}

/// Add / edit task. [projectId] fixes the project (used inside a project screen).
/// Returns true when saved.
Future<bool> showTaskForm(
  BuildContext context, {
  Map<String, dynamic>? task,
  required List<Map<String, dynamic>> projects,
  required List<Map<String, dynamic>> employees,
  int? projectId,
}) async {
  final choices = await _loadTaskOptions();
  if (!context.mounted) return false;
  final titles = choices['titles']!;
  final subs = choices['subs']!;

  final t = task;
  final fixedId = t != null ? t['project'] : projectId;

  Map<String, dynamic>? project;
  for (final p in projects) {
    if (p['id'] == fixedId) project = p;
  }

  final opts = assigneeOpts(project, employees);
  final dynamic assignee = t == null ? null : t['assigned_to'];
  // Keep the current assignee selectable (e.g. a manager given the task by the
  // admin) so just editing the task never silently un-assigns it.
  if (assignee != null && !opts.any((o) => o.value == assignee)) {
    opts.add(Opt(assignee, (t?['assigned_to_username'] ?? 'User $assignee').toString()));
  }

  return showSubmitForm(
    context,
    title: t == null ? 'New task' : 'Edit task',
    fields: [
      if (fixedId == null)
        FDef('project', 'Project',
            type: FType.select,
            required: true,
            options: [
              for (final p in projects) Opt(p['id'], p['name'].toString())
            ]),
      FDef('title', 'Title',
          type: FType.select,
          required: true,
          allowAdd: true,
          options: [for (final n in titles) Opt(n, n)],
          initial: _pick(titles, t?['title'])),
      FDef('sub_title', 'Sub title',
          type: FType.select,
          allowAdd: true,
          options: [for (final n in subs) Opt(n, n)],
          initial: _pick(subs, t?['sub_title'])),
      FDef('description', 'Description',
          type: FType.multiline, initial: t?['description']),
      FDef('assigned_to',
          project == null ? 'Assign to' : 'Assign to (project team)',
          type: FType.select, options: opts, initial: assignee),
      FDef('priority', 'Priority',
          type: FType.select,
          required: true,
          options: priorityOpts,
          initial: t?['priority'] ?? 'MEDIUM'),
      FDef('due_date', 'Due date', type: FType.date, initial: t?['due_date']),
      FDef('show_to_client', 'Show to client',
          type: FType.select,
          required: true,
          options: const [
            Opt(true, 'Yes - client-ku theriyum'),
            Opt(false, 'No - internal only'),
          ],
          initial: t?['show_to_client'] ?? false),
    ],
    submit: (values) {
      final body = cleanPayload(
        values,
        nullable: {'assigned_to', 'due_date'},
        text: {'description', 'sub_title'},
      );
      if (t == null && fixedId != null) body['project'] = fixedId;
      return t == null
          ? Api.instance.post('/api/tasks/', body)
          : Api.instance.patch('/api/tasks/${t['id']}/', body);
    },
  );
}
