import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/api.dart';
import '../../../shared/ui.dart';
import 'expense_common.dart';

/// Admin Expense Settings: categories, project budgets, recurring expenses and
/// the audit history. Opened from the gear icon, so the main tab bar stays small.
class ExpenseSettingsScreen extends StatelessWidget {
  final int initialTab;
  final VoidCallback onChanged;
  const ExpenseSettingsScreen({super.key, this.initialTab = 0, required this.onChanged});

  @override
  Widget build(BuildContext context) => DefaultTabController(
        length: 4,
        initialIndex: initialTab.clamp(0, 3),
        child: Scaffold(
          backgroundColor: kPage,
          appBar: AppBar(
            backgroundColor: Colors.white,
            foregroundColor: kInk,
            elevation: 0,
            title: const Text('Expense settings', style: TextStyle(fontWeight: FontWeight.w800)),
            bottom: const TabBar(
              labelColor: kAccent,
              unselectedLabelColor: kMuted,
              indicatorColor: kAccent,
              tabs: [Tab(text: 'Categories'), Tab(text: 'Budgets'), Tab(text: 'Recurring'), Tab(text: 'Audit log')],
            ),
          ),
          body: TabBarView(children: [
            _CategorySettings(onChanged: onChanged),
            _BudgetSettings(onChanged: onChanged),
            _RecurringSettings(onChanged: onChanged),
            const _AuditLog(),
          ]),
        ),
      );
}

// ================================================================ categories

class _CategorySettings extends StatefulWidget {
  final VoidCallback onChanged;
  const _CategorySettings({required this.onChanged});
  @override
  State<_CategorySettings> createState() => _CategorySettingsState();
}

class _CategorySettingsState extends State<_CategorySettings> {
  List<Map<String, dynamic>> cats = [];
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      await ExpenseMeta.instance.load(force: true);
      if (mounted) setState(() {
            cats = ExpenseMeta.instance.all;
            loading = false;
            error = null;
          });
    } on ApiException catch (e) {
      if (mounted) setState(() {
            error = e.message;
            loading = false;
          });
    }
  }

  Future<void> _patch(Map<String, dynamic> c, Map<String, dynamic> body) async {
    if (await guarded(context, () => Api.instance.patch('/api/expenses/categories/${c['id']}/', body))) {
      widget.onChanged();
      _load();
    }
  }

  Future<void> _edit([Map<String, dynamic>? c]) async {
    final key = TextEditingController(text: c?['key']?.toString() ?? '');
    final label = TextEditingController(text: c?['label']?.toString() ?? '');
    final form = GlobalKey<FormState>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(c == null ? 'New category' : 'Edit category'),
        content: Form(
          key: form,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextFormField(
              controller: label,
              autofocus: true,
              textCapitalization: TextCapitalization.words,
              decoration: fieldDeco('Name', hint: 'e.g. Legal fees'),
              validator: (v) => (v ?? '').trim().isEmpty ? 'Name is required' : null,
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: key,
              enabled: c == null,
              textCapitalization: TextCapitalization.characters,
              inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[A-Za-z0-9_]'))],
              maxLength: 20,
              decoration: fieldDeco('Key', hint: 'LEGAL').copyWith(
                  helperText: c == null ? 'Short code, cannot be changed later' : 'Keys cannot be changed'),
              validator: (v) => RegExp(r'^[A-Za-z][A-Za-z0-9_]{1,19}$').hasMatch((v ?? '').trim())
                  ? null
                  : 'Start with a letter, 2-20 letters/digits',
            ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () { if (form.currentState!.validate()) Navigator.pop(ctx, true); }, child: const Text('Save')),
        ],
      ),
    );
    final k = key.text.trim().toUpperCase(), l = label.text.trim();
    key.dispose();
    label.dispose();
    if (ok != true || !mounted) return;
    final done = c == null
        ? await guarded(context, () => Api.instance.post('/api/expenses/categories/', {'key': k, 'label': l}))
        : await guarded(context, () => Api.instance.patch('/api/expenses/categories/${c['id']}/', {'label': l}));
    if (done) {
      widget.onChanged();
      if (mounted) snack(context, c == null ? 'Category added.' : 'Category updated.', error: false);
      _load();
    }
  }

  Future<void> _delete(Map<String, dynamic> c) async {
    if (!await confirm(context, 'Delete category', 'Delete "${c['label']}"? Categories already used by expenses cannot be deleted - deactivate them instead.')) return;
    if (!mounted) return;
    if (await guarded(context, () => Api.instance.delete('/api/expenses/categories/${c['id']}/'))) {
      widget.onChanged();
      if (mounted) snack(context, 'Category deleted.', error: false);
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    if (loading) return const LoadingView();
    if (error != null) return ErrorView(error!, onRetry: _load);
    return Constrained(
      maxWidth: 760,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 24),
        children: [
          Row(children: [
            const Expanded(
              child: Text('Categories used when adding or editing an expense.',
                  style: TextStyle(color: kMuted, fontSize: 13)),
            ),
            FilledButton.icon(onPressed: () => _edit(), icon: const Icon(Icons.add_rounded, size: 18), label: const Text('Add')),
          ]),
          const SizedBox(height: 10),
          Panel(
            padding: EdgeInsets.zero,
            child: Column(children: [
              for (var i = 0; i < cats.length; i++) ...[
                if (i > 0) const Divider(height: 1),
                _row(cats[i]),
              ],
            ]),
          ),
        ],
      ),
    );
  }

  Widget _row(Map<String, dynamic> c) {
    final active = c['is_active'] != false;
    final protected = c['key'] == 'OTHER';
    final cat = catOf('${c['key']}');
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 8, 4, 8),
      child: Row(children: [
        Container(
          width: 34,
          height: 34,
          decoration: BoxDecoration(color: cat.color.withValues(alpha: active ? 0.13 : 0.05), borderRadius: BorderRadius.circular(9)),
          child: Icon(cat.icon, size: 18, color: active ? cat.color : kMuted),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${c['label']}', style: TextStyle(fontWeight: FontWeight.w600, color: active ? kInk : kMuted)),
            Text('${c['key']}  •  ${c['expense_count'] ?? 0} expense${c['expense_count'] == 1 ? '' : 's'}',
                style: const TextStyle(fontSize: 11.5, color: kMuted)),
          ]),
        ),
        Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.end, children: [
          Row(mainAxisSize: MainAxisSize.min, children: [
            const Text('Needs invoice', style: TextStyle(fontSize: 11, color: kMuted)),
            Transform.scale(
              scale: 0.75,
              child: Switch(value: c['requires_invoice'] != false, onChanged: (v) => _patch(c, {'requires_invoice': v})),
            ),
          ]),
          Row(mainAxisSize: MainAxisSize.min, children: [
            Text(active ? 'Active' : 'Inactive', style: const TextStyle(fontSize: 11, color: kMuted)),
            Transform.scale(
              scale: 0.75,
              child: Switch(value: active, onChanged: protected ? null : (v) => _patch(c, {'is_active': v})),
            ),
          ]),
        ]),
        PopupMenuButton<String>(
          onSelected: (v) => v == 'edit' ? _edit(c) : _delete(c),
          itemBuilder: (_) => [
            const PopupMenuItem(value: 'edit', child: Text('Rename')),
            if (!protected) const PopupMenuItem(value: 'delete', child: Text('Delete', style: TextStyle(color: kBad))),
          ],
        ),
      ]),
    );
  }
}

// ================================================================== budgets

class _BudgetSettings extends StatefulWidget {
  final VoidCallback onChanged;
  const _BudgetSettings({required this.onChanged});
  @override
  State<_BudgetSettings> createState() => _BudgetSettingsState();
}

class _BudgetSettingsState extends State<_BudgetSettings> {
  List<Map<String, dynamic>> rows = [];
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await Future.wait<dynamic>([
        Api.instance.get('/api/expenses/budgets/'),
        Api.instance.get('/api/projects/'),
      ]);
      final budgets = asMapList(r[0]);
      final known = {for (final b in budgets) b['project']};
      // list every project so a budget can be set before any money is spent
      final merged = [
        ...budgets,
        for (final p in asMapList(r[1]))
          if (!known.contains(p['id']))
            {'project': p['id'], 'project_name': p['name'], 'spent': 0, 'budget': null, 'status': 'NO_BUDGET', 'budget_id': null},
      ];
      merged.sort((a, b) => '${a['project_name']}'.toLowerCase().compareTo('${b['project_name']}'.toLowerCase()));
      if (mounted) setState(() {
            rows = merged;
            loading = false;
            error = null;
          });
    } on ApiException catch (e) {
      if (mounted) setState(() {
            error = e.message;
            loading = false;
          });
    }
  }

  Future<void> _edit(Map<String, dynamic> r) async {
    final amount = TextEditingController(text: r['budget'] == null ? '' : numOf(r['budget']).toString().replaceAll(RegExp(r'\.0+$'), ''));
    final pct = TextEditingController(text: '${r['alert_percent'] ?? 80}');
    final form = GlobalKey<FormState>();
    final res = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Budget: ${r['project_name']}'),
        content: Form(
          key: form,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text('Spent so far: ${fmtMoney(numOf(r['spent']))}', style: const TextStyle(color: kMuted, fontSize: 13)),
            const SizedBox(height: 12),
            TextFormField(
              controller: amount,
              autofocus: true,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'^\d*\.?\d{0,2}'))],
              decoration: fieldDeco('Budget amount', prefix: '₹ '),
              validator: (v) => (double.tryParse((v ?? '').trim()) ?? 0) <= 0 ? 'Enter a budget above 0' : null,
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: pct,
              keyboardType: TextInputType.number,
              inputFormatters: [FilteringTextInputFormatter.digitsOnly],
              decoration: fieldDeco('Warn me at (% of budget)'),
              validator: (v) {
                final n = int.tryParse((v ?? '').trim());
                return n == null || n < 1 || n > 100 ? 'Use 1 to 100' : null;
              },
            ),
          ]),
        ),
        actions: [
          if (r['budget_id'] != null) TextButton(onPressed: () => Navigator.pop(ctx, 'remove'), child: const Text('Remove', style: TextStyle(color: kBad))),
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(onPressed: () { if (form.currentState!.validate()) Navigator.pop(ctx, 'save'); }, child: const Text('Save')),
        ],
      ),
    );
    final a = amount.text.trim(), p = pct.text.trim();
    amount.dispose();
    pct.dispose();
    if (res == null || !mounted) return;
    bool done;
    if (res == 'remove') {
      if (!await confirm(context, 'Remove budget', 'Remove the budget for "${r['project_name']}"? Its expenses are kept.')) return;
      if (!mounted) return;
      done = await guarded(context, () => Api.instance.delete('/api/expenses/budgets/${r['budget_id']}/'));
    } else {
      done = await guarded(context, () => Api.instance.post('/api/expenses/budgets/', {'project': r['project'], 'amount': a, 'alert_percent': int.parse(p)}));
    }
    if (done) {
      widget.onChanged();
      if (mounted) snack(context, res == 'remove' ? 'Budget removed.' : 'Budget saved.', error: false);
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    if (loading) return const LoadingView();
    if (error != null) return ErrorView(error!, onRetry: _load);
    if (rows.isEmpty) {
      return const EmptyView(icon: Icons.folder_off_outlined, title: 'No projects yet', hint: 'Create a project first, then set its expense budget here.');
    }
    return Constrained(
      maxWidth: 760,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 24),
        children: [
          const Padding(
            padding: EdgeInsets.only(bottom: 10),
            child: Text('Set an expense budget per project. You are warned when spend reaches the alert level.', style: TextStyle(color: kMuted, fontSize: 13)),
          ),
          Panel(
            padding: EdgeInsets.zero,
            child: Column(children: [
              for (var i = 0; i < rows.length; i++) ...[
                if (i > 0) const Divider(height: 1),
                _row(rows[i]),
              ],
            ]),
          ),
        ],
      ),
    );
  }

  Widget _row(Map<String, dynamic> r) {
    final status = '${r['status']}';
    final color = status == 'OVER' ? kBad : status == 'WARNING' ? kWarn : status == 'OK' ? kOk : kMuted;
    final budget = r['budget'];
    final pct = numOf(r['percent']);
    return InkWell(
      onTap: () => _edit(r),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(children: [
          Row(children: [
            Expanded(child: Text('${r['project_name']}', style: const TextStyle(fontWeight: FontWeight.w600, color: kInk))),
            if (budget == null)
              const Text('Set budget', style: TextStyle(color: kAccent, fontWeight: FontWeight.w700, fontSize: 12.5))
            else
              Text('${fmtMoney(numOf(r['spent']))} / ${fmtMoney(numOf(budget))}', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13, color: color)),
          ]),
          if (budget != null) ...[
            const SizedBox(height: 6),
            ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: LinearProgressIndicator(
                value: (pct / 100).clamp(0.0, 1.0),
                minHeight: 6,
                backgroundColor: const Color(0xFFEEF2F7),
                valueColor: AlwaysStoppedAnimation(color),
              ),
            ),
            const SizedBox(height: 4),
            Row(children: [
              Text('${pct.toStringAsFixed(0)}% used  •  warn at ${r['alert_percent']}%', style: const TextStyle(fontSize: 11.5, color: kMuted)),
              const Spacer(),
              Text(status == 'OVER' ? 'Over by ${fmtMoney(-numOf(r['remaining']))}' : '${fmtMoney(numOf(r['remaining']))} left',
                  style: TextStyle(fontSize: 11.5, color: color, fontWeight: FontWeight.w600)),
            ]),
          ],
        ]),
      ),
    );
  }
}

// ================================================================= recurring

class _RecurringSettings extends StatefulWidget {
  final VoidCallback onChanged;
  const _RecurringSettings({required this.onChanged});
  @override
  State<_RecurringSettings> createState() => _RecurringSettingsState();
}

class _RecurringSettingsState extends State<_RecurringSettings> {
  List<Map<String, dynamic>> items = [];
  List<Map<String, dynamic>> projects = [];
  bool loading = true, running = false;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await Future.wait<dynamic>([
        Api.instance.get('/api/expenses/recurring/'),
        Api.instance.get('/api/projects/'),
        ExpenseMeta.instance.load(),
      ]);
      if (mounted) setState(() {
            items = asMapList(r[0]);
            projects = asMapList(r[1]);
            loading = false;
            error = null;
          });
    } on ApiException catch (e) {
      if (mounted) setState(() {
            error = e.message;
            loading = false;
          });
    }
  }

  Future<void> _runNow() async {
    setState(() => running = true);
    try {
      final r = asMap(await Api.instance.post('/api/expenses/recurring/run/'));
      final n = (r['created'] as num?)?.toInt() ?? 0;
      if (mounted) snack(context, n == 0 ? 'Nothing is due right now.' : '$n expense${n == 1 ? '' : 's'} created.', error: false);
      if (n > 0) widget.onChanged();
      await _load();
    } on ApiException catch (e) {
      if (mounted) snack(context, e.message);
    }
    if (mounted) setState(() => running = false);
  }

  Future<void> _toggle(Map<String, dynamic> r, bool on) async {
    if (await guarded(context, () => Api.instance.patch('/api/expenses/recurring/${r['id']}/', {'is_active': on}))) _load();
  }

  Future<void> _delete(Map<String, dynamic> r) async {
    if (!await confirm(context, 'Delete recurring expense', 'Delete "${r['title']}"? Expenses it already created are kept.')) return;
    if (!mounted) return;
    if (await guarded(context, () => Api.instance.delete('/api/expenses/recurring/${r['id']}/'))) {
      if (mounted) snack(context, 'Recurring expense deleted.', error: false);
      _load();
    }
  }

  Future<void> _edit([Map<String, dynamic>? r]) async {
    final saved = await showDialog<bool>(
      context: context,
      builder: (_) => _RecurringDialog(item: r, projects: projects),
    );
    if (saved == true) {
      if (mounted) snack(context, r == null ? 'Recurring expense created.' : 'Recurring expense updated.', error: false);
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    if (loading) return const LoadingView();
    if (error != null) return ErrorView(error!, onRetry: _load);
    return Constrained(
      maxWidth: 760,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 24),
        children: [
          Row(children: [
            const Expanded(child: Text('Rent, subscriptions and other fixed costs are added to the ledger automatically.', style: TextStyle(color: kMuted, fontSize: 13))),
          ]),
          const SizedBox(height: 10),
          Row(children: [
            FilledButton.icon(onPressed: () => _edit(), icon: const Icon(Icons.add_rounded, size: 18), label: const Text('New')),
            const SizedBox(width: 8),
            OutlinedButton.icon(
              onPressed: running ? null : _runNow,
              icon: running ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.play_arrow_rounded, size: 18),
              label: const Text('Run due now'),
            ),
          ]),
          const SizedBox(height: 12),
          if (items.isEmpty)
            const EmptyView(icon: Icons.repeat_rounded, title: 'No recurring expenses', hint: 'Add monthly rent or subscriptions once and they are recorded for you.')
          else
            Panel(
              padding: EdgeInsets.zero,
              child: Column(children: [
                for (var i = 0; i < items.length; i++) ...[
                  if (i > 0) const Divider(height: 1),
                  _row(items[i]),
                ],
              ]),
            ),
        ],
      ),
    );
  }

  Widget _row(Map<String, dynamic> r) {
    final active = r['is_active'] != false;
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 8, 4, 8),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Flexible(child: Text('${r['title']}', overflow: TextOverflow.ellipsis, style: TextStyle(fontWeight: FontWeight.w600, color: active ? kInk : kMuted))),
              const SizedBox(width: 6),
              Pill('${r['frequency_label']}', active ? kAccent : kMuted),
            ]),
            const SizedBox(height: 2),
            Text(
                '${fmtMoney(numOf(r['amount']))}  •  ${r['category_label'] ?? ''}'
                '${r['project_name'] != null ? '  •  ${r['project_name']}' : ''}',
                style: const TextStyle(fontSize: 12, color: kMuted)),
            Text(active ? 'Next: ${fmtDate('${r['next_run']}')}' : 'Paused', style: TextStyle(fontSize: 12, color: active ? kBrand : kWarn, fontWeight: FontWeight.w600)),
          ]),
        ),
        Transform.scale(scale: 0.8, child: Switch(value: active, onChanged: (v) => _toggle(r, v))),
        PopupMenuButton<String>(
          onSelected: (v) => v == 'edit' ? _edit(r) : _delete(r),
          itemBuilder: (_) => const [
            PopupMenuItem(value: 'edit', child: Text('Edit')),
            PopupMenuItem(value: 'delete', child: Text('Delete', style: TextStyle(color: kBad))),
          ],
        ),
      ]),
    );
  }
}

class _RecurringDialog extends StatefulWidget {
  final Map<String, dynamic>? item;
  final List<Map<String, dynamic>> projects;
  const _RecurringDialog({required this.item, required this.projects});
  @override
  State<_RecurringDialog> createState() => _RecurringDialogState();
}

class _RecurringDialogState extends State<_RecurringDialog> {
  final _form = GlobalKey<FormState>();
  late final _title = TextEditingController(text: widget.item?['title']?.toString() ?? '');
  late final _amount = TextEditingController(text: widget.item == null ? '' : numOf(widget.item!['amount']).toString().replaceAll(RegExp(r'\.0+$'), ''));
  late final _vendor = TextEditingController(text: widget.item?['vendor_name']?.toString() ?? '');
  late String _category = widget.item?['category']?.toString() ?? 'RENT';
  late String _payment = widget.item?['payment_method']?.toString() ?? 'BANK';
  late String _freq = widget.item?['frequency']?.toString() ?? 'MONTHLY';
  late String _start = widget.item?['start_date']?.toString() ?? todayStr();
  String? _end;
  int? _project;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _end = widget.item?['end_date']?.toString();
    final p = widget.item?['project'];
    _project = widget.projects.any((x) => x['id'] == p) ? p as int : null;
  }

  @override
  void dispose() {
    _title.dispose();
    _amount.dispose();
    _vendor.dispose();
    super.dispose();
  }

  Future<void> _pick(bool end) async {
    final now = DateTime.now();
    final d = await showDatePicker(
      context: context,
      initialDate: DateTime.tryParse((end ? _end : _start) ?? '') ?? now,
      firstDate: DateTime(now.year - 3),
      lastDate: DateTime(now.year + 10),
    );
    if (d != null) setState(() => end ? _end = isoDate(d) : _start = isoDate(d));
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final body = {
      'title': _title.text.trim(),
      'amount': _amount.text.trim(),
      'category': _category,
      'payment_method': _payment,
      'frequency': _freq,
      'start_date': _start,
      'end_date': _end,
      'project': _project,
      'vendor_name': _vendor.text.trim(),
    };
    try {
      if (widget.item == null) {
        await Api.instance.post('/api/expenses/recurring/', body);
      } else {
        await Api.instance.patch('/api/expenses/recurring/${widget.item!['id']}/', body);
      }
      if (mounted) Navigator.pop(context, true);
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.message;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final cats = ExpenseMeta.instance.active.isEmpty
        ? expenseCats.map((c) => {'key': c.key, 'label': c.label}).toList()
        : ExpenseMeta.instance.active;
    if (!cats.any((c) => c['key'] == _category)) _category = '${cats.first['key']}';
    return AlertDialog(
      title: Text(widget.item == null ? 'New recurring expense' : 'Edit recurring expense'),
      content: SizedBox(
        width: 420,
        child: Form(
          key: _form,
          child: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              TextFormField(
                controller: _title,
                autofocus: widget.item == null,
                textCapitalization: TextCapitalization.sentences,
                decoration: fieldDeco('Title', hint: 'e.g. Office rent'),
                validator: (v) => (v ?? '').trim().isEmpty ? 'Title is required' : null,
              ),
              const SizedBox(height: 10),
              TextFormField(
                controller: _amount,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'^\d*\.?\d{0,2}'))],
                decoration: fieldDeco('Amount', prefix: '₹ '),
                validator: (v) => (double.tryParse((v ?? '').trim()) ?? 0) <= 0 ? 'Enter an amount above 0' : null,
              ),
              const SizedBox(height: 10),
              DropdownButtonFormField<String>(
                initialValue: _category,
                isExpanded: true,
                decoration: fieldDeco('Category'),
                items: [for (final c in cats) DropdownMenuItem(value: '${c['key']}', child: Text('${c['label']}'))],
                onChanged: (v) => setState(() => _category = v ?? _category),
              ),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(
                  child: DropdownButtonFormField<String>(
                    initialValue: _freq,
                    isExpanded: true,
                    decoration: fieldDeco('Repeats'),
                    items: const [
                      DropdownMenuItem(value: 'WEEKLY', child: Text('Weekly')),
                      DropdownMenuItem(value: 'MONTHLY', child: Text('Monthly')),
                      DropdownMenuItem(value: 'QUARTERLY', child: Text('Quarterly')),
                      DropdownMenuItem(value: 'YEARLY', child: Text('Yearly')),
                    ],
                    onChanged: (v) => setState(() => _freq = v ?? _freq),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: DropdownButtonFormField<String>(
                    initialValue: _payment,
                    isExpanded: true,
                    decoration: fieldDeco('Paid via'),
                    items: [for (final o in paymentOpts) DropdownMenuItem(value: o.value as String, child: Text(o.label))],
                    onChanged: (v) => setState(() => _payment = v ?? _payment),
                  ),
                ),
              ]),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(
                  child: InkWell(
                    onTap: () => _pick(false),
                    child: InputDecorator(decoration: fieldDeco('Starts'), child: Text(fmtDate(_start))),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: InkWell(
                    onTap: () => _pick(true),
                    child: InputDecorator(
                      decoration: fieldDeco('Ends (optional)', suffix: _end == null ? null : IconButton(icon: const Icon(Icons.close_rounded, size: 16), onPressed: () => setState(() => _end = null))),
                      child: Text(_end == null ? 'Never' : fmtDate(_end!)),
                    ),
                  ),
                ),
              ]),
              if (widget.projects.isNotEmpty) ...[
                const SizedBox(height: 10),
                DropdownButtonFormField<int?>(
                  initialValue: _project,
                  isExpanded: true,
                  decoration: fieldDeco('Project (optional)'),
                  items: [
                    const DropdownMenuItem<int?>(value: null, child: Text('No project')),
                    for (final p in widget.projects) DropdownMenuItem<int?>(value: p['id'] as int, child: Text('${p['name']}', overflow: TextOverflow.ellipsis)),
                  ],
                  onChanged: (v) => setState(() => _project = v),
                ),
              ],
              const SizedBox(height: 10),
              TextFormField(controller: _vendor, textCapitalization: TextCapitalization.words, decoration: fieldDeco('Vendor (optional)')),
              if (_error != null) ...[
                const SizedBox(height: 10),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(color: Colors.red.shade50, borderRadius: BorderRadius.circular(8)),
                  child: Text(_error!, style: TextStyle(color: Colors.red.shade900, fontSize: 12.5)),
                ),
              ],
            ]),
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(
          onPressed: _busy ? null : _save,
          child: _busy ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white)) : const Text('Save'),
        ),
      ],
    );
  }
}

// ==================================================================== audit

class _AuditLog extends StatefulWidget {
  const _AuditLog();
  @override
  State<_AuditLog> createState() => _AuditLogState();
}

class _AuditLogState extends State<_AuditLog> {
  final _search = TextEditingController();
  Timer? _debounce;
  List<Map<String, dynamic>> rows = [];
  String type = 'ALL';
  int page = 1, totalPages = 1, count = 0;
  bool loading = true, firstLoad = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  Future<void> _load({int? toPage}) async {
    if (toPage != null) page = toPage;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final r = asMap(await Api.instance.get('/api/expenses/audit/', query: {
        if (type != 'ALL') 'entity_type': type,
        if (_search.text.trim().isNotEmpty) 'q': _search.text.trim(),
        'page': '$page',
        'page_size': '30',
      }));
      if (!mounted) return;
      setState(() {
        rows = asMapList(r['results']);
        page = (r['page'] as num?)?.toInt() ?? 1;
        totalPages = (r['total_pages'] as num?)?.toInt() ?? 1;
        count = (r['count'] as num?)?.toInt() ?? 0;
        loading = false;
        firstLoad = false;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() {
            error = e.message;
            loading = false;
            firstLoad = false;
          });
    }
  }

  (IconData, Color) _look(String action) {
    if (action.startsWith('CREATE')) return (Icons.add_circle_outline_rounded, kOk);
    if (action.startsWith('DELETE') || action == 'DOC_DELETE') return (Icons.delete_outline_rounded, kBad);
    if (action == 'CLAIM_APPROVED') return (Icons.check_circle_outline_rounded, kOk);
    if (action == 'CLAIM_REJECTED') return (Icons.cancel_outlined, kBad);
    if (action.startsWith('DOC_')) return (Icons.attach_file_rounded, kAccent);
    if (action == 'EXPORT') return (Icons.download_rounded, kMuted);
    if (action == 'RECURRING_GENERATED') return (Icons.repeat_rounded, kMuted);
    return (Icons.edit_outlined, kWarn);
  }

  @override
  Widget build(BuildContext context) {
    return Constrained(
      maxWidth: 820,
      child: RefreshIndicator(
        onRefresh: () => _load(),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(14, 12, 14, 24),
          children: [
            TextField(
              controller: _search,
              onChanged: (_) {
                _debounce?.cancel();
                _debounce = Timer(const Duration(milliseconds: 400), () {
                  page = 1;
                  _load();
                });
              },
              decoration: InputDecoration(
                hintText: 'Search activity or user',
                prefixIcon: const Icon(Icons.search_rounded, size: 20),
                isDense: true,
                filled: true,
                fillColor: Colors.white,
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: const BorderSide(color: kBorder)),
                enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: const BorderSide(color: kBorder)),
              ),
            ),
            const SizedBox(height: 8),
            SizedBox(
              height: 38,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                for (final o in const [
                  ('ALL', 'All'), ('EXPENSE', 'Expenses'), ('CLAIM', 'Claims'), ('DOCUMENT', 'Documents'),
                  ('BUDGET', 'Budgets'), ('RECURRING', 'Recurring'), ('CATEGORY', 'Categories'),
                ])
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      label: Text(o.$2),
                      selected: type == o.$1,
                      onSelected: (_) {
                        type = o.$1;
                        page = 1;
                        _load();
                      },
                    ),
                  ),
              ]),
            ),
            const SizedBox(height: 8),
            if (loading && !firstLoad) const LinearProgressIndicator(minHeight: 2),
            if (firstLoad)
              const LoadingView()
            else if (error != null)
              ErrorView(error!, onRetry: () => _load())
            else if (rows.isEmpty)
              const EmptyView(icon: Icons.history_rounded, title: 'No activity found', hint: 'Changes to expenses, documents and approvals are recorded here.')
            else ...[
              Panel(
                padding: EdgeInsets.zero,
                child: Column(children: [
                  for (var i = 0; i < rows.length; i++) ...[
                    if (i > 0) const Divider(height: 1, indent: 54),
                    _row(rows[i]),
                  ],
                ]),
              ),
              if (totalPages > 1) PageBar(page: page, totalPages: totalPages, count: count, onPage: (p) => _load(toPage: p)),
            ],
          ],
        ),
      ),
    );
  }

  Widget _row(Map<String, dynamic> r) {
    final look = _look('${r['action']}');
    final note = asMap(r['details'])['note'];
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Container(
          width: 30,
          height: 30,
          decoration: BoxDecoration(color: look.$2.withValues(alpha: 0.12), borderRadius: BorderRadius.circular(8)),
          child: Icon(look.$1, size: 16, color: look.$2),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${r['summary']}', style: const TextStyle(fontSize: 13.5, color: kInk)),
            if (note != null && '$note'.isNotEmpty)
              Text('"$note"', style: const TextStyle(fontSize: 12, fontStyle: FontStyle.italic, color: kMuted)),
            const SizedBox(height: 2),
            Text('${r['actor_name']}  •  ${r['entity_label']}  •  ${fmtDateTimeShort(r['created_at'])}',
                style: const TextStyle(fontSize: 11.5, color: kMuted)),
          ]),
        ),
      ]),
    );
  }
}
