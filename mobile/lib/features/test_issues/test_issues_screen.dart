import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../../core/api.dart';
import '../../shared/ui.dart';

// "Test Issues": findings from testing a project, one row per finding.
//   Page | Section | Screenshot | Current behavior / Issue | Requested change | Status
// Everyone on the project's team (and the Admin) can add and edit them and set
// any status. Only the Admin / project manager, or whoever reported an issue,
// can delete it.

const List<String> kIssueStatuses = [
  'OPEN',
  'IN_PROGRESS',
  'FIXED',
  'VERIFIED',
  'WONT_FIX',
];

const int _maxScreenshotBytes = 2 * 1024 * 1024;

String issueStatusLabel(String s) {
  switch (s) {
    case 'FIXED':
      return 'Fixed - Retest';
    case 'WONT_FIX':
      return "Won't Fix";
    default:
      return pretty(s);
  }
}

Color issueStatusColor(String s) {
  switch (s) {
    case 'OPEN':
      return Colors.red;
    case 'IN_PROGRESS':
      return Colors.blue;
    case 'FIXED':
      return Colors.orange;
    case 'VERIFIED':
      return Colors.green;
    default:
      return Colors.grey;
  }
}

class IssueStatusChip extends StatelessWidget {
  final String status;
  final bool dropdown;
  const IssueStatusChip(this.status, {super.key, this.dropdown = false});

  @override
  Widget build(BuildContext context) {
    final c = issueStatusColor(status);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: c.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            issueStatusLabel(status),
            style: TextStyle(color: c, fontSize: 12, fontWeight: FontWeight.w600),
          ),
          if (dropdown) Icon(Icons.arrow_drop_down, size: 18, color: c),
        ],
      ),
    );
  }
}

// ===================================================================== SCREEN

class TestIssuesScreen extends StatefulWidget {
  final int projectId;
  final String projectName;

  /// Admin / project manager: may also delete issues reported by others.
  /// (Everyone on the team can add, edit and set any status.)
  final bool canManage;

  const TestIssuesScreen({
    super.key,
    required this.projectId,
    required this.projectName,
    required this.canManage,
  });

  @override
  State<TestIssuesScreen> createState() => _TestIssuesScreenState();
}

class _TestIssuesScreenState extends State<TestIssuesScreen>
    with LivePolling<TestIssuesScreen> {
  List<Map<String, dynamic>> issues = [];
  String filter = 'ALL';
  String? error;
  bool loaded = false;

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
      final data = await Api.instance.get(
        '/api/test-issues/',
        query: {'project': widget.projectId.toString()},
      );
      if (!mounted) return;
      setState(() {
        issues = asMapList(data);
        error = null;
        loaded = true;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  Future<void> _add() async {
    final saved = await showIssueForm(context, projectId: widget.projectId);
    if (saved) refresh();
  }

  Future<void> _edit(Map<String, dynamic> issue) async {
    final saved = await showIssueForm(
      context,
      projectId: widget.projectId,
      issue: issue,
    );
    if (saved) refresh();
  }

  Future<void> _delete(Map<String, dynamic> issue) async {
    if (!await confirm(context, 'Delete issue',
        '"${issue['page']}" issue delete pannanuma?')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(
        context, () => Api.instance.delete('/api/test-issues/${issue['id']}/'))) {
      refresh();
    }
  }

  Future<void> _setStatus(Map<String, dynamic> issue, String status) async {
    if (await guarded(
        context,
        () => Api.instance
            .patch('/api/test-issues/${issue['id']}/', {'status': status}))) {
      refresh();
    }
  }

  /// Delete is for the Admin / project manager or the person who reported it.
  bool _canDelete(Map<String, dynamic> issue) =>
      widget.canManage ||
      (issue['reported_by'] != null &&
          issue['reported_by'] == Api.instance.userId);

  int _count(String status) =>
      issues.where((i) => i['status'] == status).length;

  @override
  Widget build(BuildContext context) {
    final shown = filter == 'ALL'
        ? issues
        : issues.where((i) => i['status'] == filter).toList();

    return Scaffold(
      appBar: gradientAppBar(
        color: const Color(0xFFDC2626),
        title: Text('Test Issues - ${widget.projectName}'),
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _add,
        icon: const Icon(Icons.bug_report_outlined),
        label: const Text('Add issue'),
      ),
      body: !loaded && error == null
          ? const Center(child: CircularProgressIndicator())
          : Column(
              children: [
                SizedBox(
                  height: 56,
                  child: ListView(
                    scrollDirection: Axis.horizontal,
                    padding:
                        const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                    children: [
                      for (final s in ['ALL', ...kIssueStatuses])
                        Padding(
                          padding: const EdgeInsets.only(right: 8),
                          child: ChoiceChip(
                            label: Text(
                              s == 'ALL'
                                  ? 'All (${issues.length})'
                                  : '${issueStatusLabel(s)} (${_count(s)})',
                            ),
                            selected: filter == s,
                            onSelected: (_) => setState(() => filter = s),
                          ),
                        ),
                    ],
                  ),
                ),
                Expanded(
                  child: RefreshIndicator(
                    onRefresh: refresh,
                    child: LayoutBuilder(
                      builder: (context, box) {
                        final wide = box.maxWidth >= 900;
                        return ListView(
                          padding: const EdgeInsets.fromLTRB(16, 4, 16, 90),
                          children: [
                            if (error != null) ErrorBanner(error!),
                            if (shown.isEmpty)
                              EmptyState(
                                issues.isEmpty
                                    ? 'Inum test issues illa.'
                                    : 'Intha status-la issues illa.',
                              ),
                            if (shown.isNotEmpty && wide) _table(shown),
                            if (shown.isNotEmpty && !wide)
                              for (final i in shown) _card(i),
                          ],
                        );
                      },
                    ),
                  ),
                ),
              ],
            ),
    );
  }

  // ------------------------------------------------------------ status menu
  Widget _statusMenu(Map<String, dynamic> issue) {
    final current = issue['status'].toString();
    final options = kIssueStatuses.where((s) => s != current).toList();
    return PopupMenuButton<String>(
      tooltip: 'Change status',
      onSelected: (s) => _setStatus(issue, s),
      itemBuilder: (_) => [
        for (final s in options)
          PopupMenuItem(value: s, child: Text('Mark ${issueStatusLabel(s)}')),
      ],
      child: IssueStatusChip(current, dropdown: true),
    );
  }

  // ------------------------------------------------------------------ table
  Widget _table(List<Map<String, dynamic>> rows) {
    const head = TextStyle(fontWeight: FontWeight.w700, fontSize: 13);
    Widget cell(Widget child) =>
        Padding(padding: const EdgeInsets.all(10), child: child);

    final border = BorderSide(color: Colors.grey.shade300);
    return Card(
      child: Table(
        columnWidths: const {
          0: FlexColumnWidth(1.1),
          1: FlexColumnWidth(1.1),
          2: FixedColumnWidth(150),
          3: FlexColumnWidth(2),
          4: FlexColumnWidth(2),
          5: FixedColumnWidth(150),
          6: FixedColumnWidth(96),
        },
        defaultVerticalAlignment: TableCellVerticalAlignment.top,
        children: [
          TableRow(
            decoration: BoxDecoration(
              color: Colors.grey.shade100,
              border: Border(bottom: border),
            ),
            children: [
              for (final h in const [
                'Page',
                'Section',
                'Screenshot',
                'Current behavior / Issue',
                'Requested change',
                'Status',
                '',
              ])
                cell(Text(h, style: head)),
            ],
          ),
          for (final i in rows)
            TableRow(
              decoration: BoxDecoration(border: Border(bottom: border)),
              children: [
                cell(Text(i['page'].toString(),
                    style: const TextStyle(fontWeight: FontWeight.w600))),
                cell(Text(i['section'].toString().isEmpty
                    ? '-'
                    : i['section'].toString())),
                cell(IssueImage(issue: i, width: 130, height: 84)),
                cell(Text(i['current_behavior'].toString())),
                cell(Text(i['requested_change'].toString())),
                cell(_statusMenu(i)),
                cell(Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    IconButton(
                      tooltip: 'Edit',
                      icon: const Icon(Icons.edit, size: 18),
                      onPressed: () => _edit(i),
                    ),
                    if (_canDelete(i))
                      IconButton(
                        tooltip: 'Delete',
                        icon: const Icon(Icons.delete_outline, size: 18),
                        onPressed: () => _delete(i),
                      ),
                  ],
                )),
              ],
            ),
        ],
      ),
    );
  }

  // ------------------------------------------------------------------- card
  Widget _labeled(String label, String value) => Padding(
        padding: const EdgeInsets.only(top: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label,
                style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: Colors.grey.shade600)),
            const SizedBox(height: 2),
            Text(value),
          ],
        ),
      );

  Widget _card(Map<String, dynamic> i) {
    final section = i['section'].toString();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    section.isEmpty ? i['page'].toString() : '${i['page']}  >  $section',
                    style: const TextStyle(
                        fontWeight: FontWeight.bold, fontSize: 16),
                  ),
                ),
                PopupMenuButton<String>(
                  onSelected: (v) => v == 'edit' ? _edit(i) : _delete(i),
                  itemBuilder: (_) => [
                    const PopupMenuItem(value: 'edit', child: Text('Edit')),
                    if (_canDelete(i))
                      const PopupMenuItem(value: 'delete', child: Text('Delete')),
                  ],
                ),
              ],
            ),
            if (i['has_screenshot'] == true) ...[
              const SizedBox(height: 10),
              IssueImage(issue: i, height: 170),
            ],
            _labeled('Current behavior / Issue', i['current_behavior'].toString()),
            _labeled('Requested change', i['requested_change'].toString()),
            const SizedBox(height: 12),
            Row(
              children: [
                _statusMenu(i),
                const Spacer(),
                Text(
                  'by ${i['reported_by_name'] ?? '-'}',
                  style: TextStyle(color: Colors.grey.shade600, fontSize: 12),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

// ================================================================== SCREENSHOT

final Map<String, Uint8List> _imageCache = {};

/// Thumbnail of an issue's screenshot (needs the login token, so it is fetched
/// through [Api] instead of Image.network). Tap to view full size.
class IssueImage extends StatefulWidget {
  final Map<String, dynamic> issue;
  final double? width;
  final double height;

  const IssueImage({
    super.key,
    required this.issue,
    this.width,
    required this.height,
  });

  @override
  State<IssueImage> createState() => _IssueImageState();
}

class _IssueImageState extends State<IssueImage> {
  Uint8List? bytes;
  bool failed = false;

  static String _keyOf(Map<String, dynamic> i) => '${i['id']}-${i['updated_at']}';

  @override
  void initState() {
    super.initState();
    bytes = _imageCache[_keyOf(widget.issue)];
    if (bytes == null) _fetch();
  }

  @override
  void didUpdateWidget(IssueImage old) {
    super.didUpdateWidget(old);
    if (_keyOf(old.issue) != _keyOf(widget.issue)) {
      bytes = _imageCache[_keyOf(widget.issue)];
      failed = false;
      if (bytes == null) _fetch();
    }
  }

  Future<void> _fetch() async {
    if (widget.issue['has_screenshot'] != true) return;
    final key = _keyOf(widget.issue);
    try {
      final data = await Api.instance
          .getBytes('/api/test-issues/${widget.issue['id']}/screenshot/');
      _imageCache[key] = data;
      if (mounted && key == _keyOf(widget.issue)) setState(() => bytes = data);
    } catch (_) {
      if (mounted) setState(() => failed = true);
    }
  }

  void _zoom() {
    final b = bytes;
    if (b == null) return;
    showDialog<void>(
      context: context,
      builder: (ctx) => Dialog(
        insetPadding: const EdgeInsets.all(12),
        child: Stack(
          children: [
            InteractiveViewer(child: Image.memory(b, fit: BoxFit.contain)),
            Positioned(
              right: 4,
              top: 4,
              child: IconButton.filled(
                onPressed: () => Navigator.pop(ctx),
                icon: const Icon(Icons.close),
              ),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (widget.issue['has_screenshot'] != true) {
      return Text('No screenshot',
          style: TextStyle(color: Colors.grey.shade500, fontSize: 12));
    }
    return GestureDetector(
      onTap: _zoom,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(8),
        child: Container(
          width: widget.width ?? double.infinity,
          height: widget.height,
          color: Colors.grey.shade200,
          alignment: Alignment.center,
          child: bytes != null
              ? Image.memory(bytes!,
                  width: widget.width ?? double.infinity,
                  height: widget.height,
                  fit: BoxFit.cover)
              : failed
                  ? const Icon(Icons.broken_image_outlined)
                  : const SizedBox(
                      width: 20,
                      height: 20,
                      child: CircularProgressIndicator(strokeWidth: 2)),
        ),
      ),
    );
  }
}

// ======================================================================== FORM

String _mimeFor(XFile f) {
  final m = f.mimeType;
  if (m != null && m.startsWith('image/')) return m;
  final n = f.name.toLowerCase();
  if (n.endsWith('.png')) return 'image/png';
  if (n.endsWith('.webp')) return 'image/webp';
  return 'image/jpeg';
}

/// Add (issue == null) or edit an issue. Returns true when something was saved.
Future<bool> showIssueForm(
  BuildContext context, {
  required int projectId,
  Map<String, dynamic>? issue,
}) async {
  final editing = issue != null;
  final page = TextEditingController(text: issue?['page']?.toString() ?? '');
  final section =
      TextEditingController(text: issue?['section']?.toString() ?? '');
  final current =
      TextEditingController(text: issue?['current_behavior']?.toString() ?? '');
  final requested =
      TextEditingController(text: issue?['requested_change']?.toString() ?? '');
  final formKey = GlobalKey<FormState>();

  String status = issue?['status']?.toString() ?? 'OPEN';
  Uint8List? picked;
  String pickedMime = 'image/png';
  final bool hadScreenshot = issue?['has_screenshot'] == true;
  bool removed = false;
  bool saving = false;

  final saved = await showDialog<bool>(
    context: context,
    barrierDismissible: false,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setSt) {
        Future<void> pick() async {
          try {
            final x = await ImagePicker().pickImage(
              source: ImageSource.gallery,
              maxWidth: 1600,
              imageQuality: 80,
            );
            if (x == null) return;
            final b = await x.readAsBytes();
            if (b.length > _maxScreenshotBytes) {
              if (ctx.mounted) {
                snack(ctx, 'Screenshot 2 MB-ku kammiya irukkanum.');
              }
              return;
            }
            setSt(() {
              picked = b;
              pickedMime = _mimeFor(x);
              removed = false;
            });
          } catch (_) {
            if (ctx.mounted) snack(ctx, 'Image select panna mudiyala.');
          }
        }

        Future<void> save() async {
          if (!formKey.currentState!.validate()) return;
          setSt(() => saving = true);
          final body = <String, dynamic>{
            'project': projectId,
            'page': page.text.trim(),
            'section': section.text.trim(),
            'current_behavior': current.text.trim(),
            'requested_change': requested.text.trim(),
            if (editing) 'status': status,
            if (picked != null) 'screenshot_base64': base64Encode(picked!),
            if (picked != null) 'screenshot_mime_type': pickedMime,
            if (picked == null && removed) 'remove_screenshot': true,
          };
          final ok = await guarded(
            ctx,
            () => editing
                ? Api.instance.patch('/api/test-issues/${issue?['id']}/', body)
                : Api.instance.post('/api/test-issues/', body),
          );
          if (!ctx.mounted) return;
          if (ok) {
            Navigator.pop(ctx, true);
          } else {
            setSt(() => saving = false);
          }
        }

        String? req(String? v) =>
            (v == null || v.trim().isEmpty) ? 'Required' : null;

        return AlertDialog(
          title: Text(editing ? 'Edit issue' : 'Add test issue'),
          content: SizedBox(
            width: 520,
            child: SingleChildScrollView(
              child: Form(
                key: formKey,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextFormField(
                      controller: page,
                      decoration: const InputDecoration(
                          labelText: 'Page *', hintText: 'e.g. Login'),
                      validator: req,
                    ),
                    const SizedBox(height: 10),
                    TextFormField(
                      controller: section,
                      decoration: const InputDecoration(
                          labelText: 'Section', hintText: 'e.g. Header / Form'),
                    ),
                    const SizedBox(height: 10),
                    TextFormField(
                      controller: current,
                      minLines: 2,
                      maxLines: 5,
                      decoration: const InputDecoration(
                          labelText: 'Current behavior / Issue *'),
                      validator: req,
                    ),
                    const SizedBox(height: 10),
                    TextFormField(
                      controller: requested,
                      minLines: 2,
                      maxLines: 5,
                      decoration:
                          const InputDecoration(labelText: 'Requested change *'),
                      validator: req,
                    ),
                    if (editing) ...[
                      const SizedBox(height: 10),
                      DropdownButtonFormField<String>(
                        initialValue: status,
                        decoration: const InputDecoration(labelText: 'Status'),
                        items: [
                          for (final s in kIssueStatuses)
                            DropdownMenuItem(
                                value: s, child: Text(issueStatusLabel(s))),
                        ],
                        onChanged: (v) => setSt(() => status = v ?? status),
                      ),
                    ],
                    const SizedBox(height: 14),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: Text('Screenshot',
                          style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w700,
                              color: Colors.grey.shade700)),
                    ),
                    const SizedBox(height: 6),
                    if (picked != null)
                      ClipRRect(
                        borderRadius: BorderRadius.circular(8),
                        child: Image.memory(picked!, height: 140, fit: BoxFit.cover),
                      )
                    else if (hadScreenshot && !removed)
                      IssueImage(issue: issue ?? const {}, width: 220, height: 140),
                    Wrap(
                      spacing: 8,
                      children: [
                        OutlinedButton.icon(
                          onPressed: saving ? null : pick,
                          icon: const Icon(Icons.image_outlined),
                          label: Text(picked != null || (hadScreenshot && !removed)
                              ? 'Change'
                              : 'Attach screenshot'),
                        ),
                        if (picked != null || (hadScreenshot && !removed))
                          TextButton(
                            onPressed: saving
                                ? null
                                : () => setSt(() {
                                      picked = null;
                                      removed = hadScreenshot;
                                    }),
                            child: const Text('Remove'),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: saving ? null : () => Navigator.pop(ctx, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: saving ? null : save,
              child: saving
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2))
                  : const Text('Save'),
            ),
          ],
        );
      },
    ),
  );

  page.dispose();
  section.dispose();
  current.dispose();
  requested.dispose();
  return saved ?? false;
}

/// Can this user add / edit / delete test issues of [project]?
/// Mirrors the server rule (managed_projects): Super Admin, or a manager who is
/// the project's manager / creator. Everyone else on the team is read + status only.
bool canManageTestIssues(Map<String, dynamic> project) {
  final role = Api.instance.role;
  if (role == 'SUPER_ADMIN') return true;
  if (role != 'MANAGER') return false;
  final me = Api.instance.userId;
  return me != null &&
      (project['project_manager'] == me || project['created_by'] == me);
}

/// Bug icon for the project screen's AppBar (with a red badge of pending
/// issues). Only shown on a project screen, so only that project's team
/// (and Admin) ever see it; the server filters the issues the same way.
class TestIssuesAction extends StatelessWidget {
  final int projectId;
  final String projectName;
  final bool canManage;
  final int openCount;

  const TestIssuesAction({
    super.key,
    required this.projectId,
    required this.projectName,
    required this.canManage,
    this.openCount = 0,
  });

  @override
  Widget build(BuildContext context) {
    return IconButton(
      tooltip: openCount > 0
          ? 'Test Issues ($openCount pending)'
          : 'Test Issues',
      icon: Badge(
        isLabelVisible: openCount > 0,
        label: Text(openCount > 99 ? '99+' : '$openCount'),
        child: const Icon(Icons.bug_report_outlined),
      ),
      onPressed: () => Navigator.of(context).push(
        MaterialPageRoute<void>(
          builder: (_) => TestIssuesScreen(
            projectId: projectId,
            projectName: projectName,
            canManage: canManage,
          ),
        ),
      ),
    );
  }
}
