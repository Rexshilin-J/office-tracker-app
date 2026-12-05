import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../core/api.dart';
import '../../../shared/ui.dart';
import 'expense_common.dart';

bool needsInvoice(String categoryKey) {
  for (final c in ExpenseMeta.instance.all) {
    if (c['key'] == categoryKey) return c['requires_invoice'] != false;
  }
  return categoryKey != 'SALARY' && categoryKey != 'OTHER';
}

const List<(String, String)> kSortOptions = [
  ('Newest first', '-date'),
  ('Oldest first', 'date'),
  ('Amount: high to low', '-amount'),
  ('Amount: low to high', 'amount'),
  ('Title A-Z', 'title'),
  ('Category', 'category'),
];

// =================================================================== list

class ExpenseListView extends StatefulWidget {
  /// Called after any change so other tabs (dashboard) can refresh.
  final VoidCallback? onChanged;

  /// Set by the dashboard to open this tab with a filter (consumed once).
  final ValueNotifier<Map<String, String>?>? externalFilters;
  const ExpenseListView({super.key, this.onChanged, this.externalFilters});

  @override
  State<ExpenseListView> createState() => _ExpenseListViewState();
}

class _ExpenseListViewState extends State<ExpenseListView> with AutomaticKeepAliveClientMixin {
  final _search = TextEditingController();
  Timer? _debounce;
  List<Map<String, dynamic>> items = [];
  List<Map<String, dynamic>> projects = [];
  Map<String, String> filters = {};
  String ordering = '-date';
  int page = 1;
  int totalPages = 1;
  int count = 0;
  double total = 0;
  bool loading = true;
  bool firstLoad = true;
  String? error;
  final Set<int> selected = {};

  @override
  bool get wantKeepAlive => true;

  @override
  void initState() {
    super.initState();
    widget.externalFilters?.addListener(_applyExternal);
    _boot();
  }

  void _applyExternal() {
    final f = widget.externalFilters?.value;
    if (f == null) return;
    widget.externalFilters!.value = null;
    _search.clear();
    filters = {...f};
    page = 1;
    selected.clear();
    _load();
  }

  @override
  void dispose() {
    widget.externalFilters?.removeListener(_applyExternal);
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  Future<void> _boot() async {
    try {
      await ExpenseMeta.instance.load();
      projects = asMapList(await Api.instance.get('/api/projects/'));
    } on ApiException {
      // The list itself reports errors; categories/projects just fall back.
    }
    await _load();
  }

  Future<void> _load({int? toPage}) async {
    if (toPage != null) page = toPage;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final q = <String, String>{
        ...filters,
        if (_search.text.trim().isNotEmpty) 'q': _search.text.trim(),
        'ordering': ordering,
        'page': '$page',
        'page_size': '20',
      };
      final r = asMap(await Api.instance.get('/api/expenses/', query: q));
      if (!mounted) return;
      setState(() {
        items = asMapList(r['results']);
        page = (r['page'] as num?)?.toInt() ?? 1;
        totalPages = (r['total_pages'] as num?)?.toInt() ?? 1;
        count = (r['count'] as num?)?.toInt() ?? 0;
        total = numOf(r['total_amount']);
        loading = false;
        firstLoad = false;
      });
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          error = e.message;
          loading = false;
          firstLoad = false;
        });
      }
    }
  }

  void _changed() {
    widget.onChanged?.call();
    _load();
  }

  void _onSearch(String _) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () {
      page = 1;
      _load();
    });
  }

  Future<void> _openForm([Map<String, dynamic>? e]) async {
    final saved = await showExpenseForm(context, expense: e, projects: projects);
    if (saved) _changed();
  }

  Future<void> _openDetail(Map<String, dynamic> e) async {
    await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      useSafeArea: true,
      builder: (_) => _ExpenseDetail(expenseId: e['id'] as int, projects: projects),
    );
    // Dismissing by swipe / tapping outside returns null, so always refresh.
    if (mounted) _changed();
  }

  Future<void> _openFilters() async {
    final r = await showModalBottomSheet<Map<String, String>>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      useSafeArea: true,
      builder: (_) => _FilterSheet(initial: filters, projects: projects),
    );
    if (r != null) {
      filters = r;
      page = 1;
      _load();
    }
  }

  String _filterLabel(String k, String v) {
    switch (k) {
      case 'category':
        return catOf(v).label;
      case 'payment_method':
        return paymentOpts.firstWhere((o) => o.value == v, orElse: () => Opt(v, v)).label;
      case 'project':
        final p = projects.where((x) => '${x['id']}' == v);
        return p.isEmpty ? 'Project' : '${p.first['name']}';
      case 'from':
        return 'From ${fmtDate(v)}';
      case 'to':
        return 'To ${fmtDate(v)}';
      case 'min_amount':
        return 'Min ${fmtMoney(numOf(v))}';
      case 'max_amount':
        return 'Max ${fmtMoney(numOf(v))}';
      case 'has_document':
        return v == 'true' ? 'Has documents' : 'No documents';
      case 'missing_invoice':
        return 'Missing invoice';
    }
    return v;
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return Scaffold(
      backgroundColor: Colors.transparent,
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _openForm(),
        icon: const Icon(Icons.add_rounded),
        label: const Text('Add expense'),
      ),
      body: Constrained(
        child: RefreshIndicator(
          onRefresh: () => _load(),
          child: ListView(
            padding: const EdgeInsets.fromLTRB(14, 12, 14, 96),
            children: [
              _toolbar(),
              if (filters.isNotEmpty) ...[const SizedBox(height: 8), _activeFilters()],
              const SizedBox(height: 8),
              if (selected.isNotEmpty) _selectionBar(),
              if (!firstLoad && error == null)
                Padding(
                  padding: const EdgeInsets.fromLTRB(2, 2, 2, 8),
                  child: Text('$count expense${count == 1 ? '' : 's'}  •  ${fmtMoney(total)}',
                      style: const TextStyle(fontSize: 12.5, color: kMuted)),
                ),
              if (loading && !firstLoad) const LinearProgressIndicator(minHeight: 2),
              if (firstLoad)
                const LoadingView()
              else if (error != null)
                ErrorView(error!, onRetry: () => _load())
              else if (items.isEmpty)
                EmptyView(
                  icon: Icons.receipt_long_outlined,
                  title: filters.isEmpty && _search.text.isEmpty ? 'No expenses yet' : 'No matching expenses',
                  hint: filters.isEmpty && _search.text.isEmpty
                      ? 'Add your first expense to start tracking spend.'
                      : 'Try a different search or clear the filters.',
                  action: filters.isEmpty && _search.text.isEmpty
                      ? FilledButton.icon(
                          onPressed: () => _openForm(),
                          icon: const Icon(Icons.add_rounded),
                          label: const Text('Add expense'))
                      : TextButton(
                          onPressed: () {
                            _search.clear();
                            filters = {};
                            page = 1;
                            _load();
                          },
                          child: const Text('Clear filters')),
                )
              else ...[
                Panel(
                  padding: EdgeInsets.zero,
                  child: Column(children: [
                    for (var i = 0; i < items.length; i++) ...[
                      if (i > 0) const Divider(height: 1, indent: 62),
                      _tile(items[i]),
                    ],
                  ]),
                ),
                if (totalPages > 1)
                  PageBar(page: page, totalPages: totalPages, count: count, onPage: (p) => _load(toPage: p)),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _toolbar() {
    return Row(children: [
      Expanded(
        child: TextField(
          controller: _search,
          onChanged: _onSearch,
          textInputAction: TextInputAction.search,
          decoration: InputDecoration(
            hintText: 'Search title, vendor, invoice no, GSTIN',
            prefixIcon: const Icon(Icons.search_rounded, size: 20),
            suffixIcon: _search.text.isEmpty
                ? null
                : IconButton(
                    icon: const Icon(Icons.close_rounded, size: 18),
                    onPressed: () {
                      _search.clear();
                      page = 1;
                      _load();
                    }),
            isDense: true,
            filled: true,
            fillColor: Colors.white,
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: const BorderSide(color: kBorder)),
            enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: const BorderSide(color: kBorder)),
          ),
        ),
      ),
      const SizedBox(width: 6),
      Badge(
        isLabelVisible: filters.isNotEmpty,
        label: Text('${filters.length}'),
        child: IconButton.outlined(
          tooltip: 'Filters',
          onPressed: _openFilters,
          icon: const Icon(Icons.filter_list_rounded),
        ),
      ),
      PopupMenuButton<String>(
        tooltip: 'Sort',
        icon: const Icon(Icons.swap_vert_rounded),
        onSelected: (v) {
          ordering = v;
          page = 1;
          _load();
        },
        itemBuilder: (_) => [
          for (final o in kSortOptions)
            CheckedPopupMenuItem<String>(value: o.$2, checked: ordering == o.$2, child: Text(o.$1)),
        ],
      ),
    ]);
  }

  Widget _activeFilters() => Wrap(spacing: 6, runSpacing: 4, children: [
        for (final e in filters.entries)
          InputChip(
            label: Text(_filterLabel(e.key, e.value), style: const TextStyle(fontSize: 12)),
            visualDensity: VisualDensity.compact,
            onDeleted: () {
              filters = {...filters}..remove(e.key);
              page = 1;
              _load();
            },
          ),
      ]);

  Widget _selectionBar() => Container(
        margin: const EdgeInsets.only(bottom: 8),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
        decoration: BoxDecoration(color: const Color(0xFFEAF1FF), borderRadius: BorderRadius.circular(10)),
        child: Row(children: [
          Text('${selected.length} selected', style: const TextStyle(fontWeight: FontWeight.w700, color: kBrand)),
          const Spacer(),
          TextButton.icon(
            onPressed: () => openSignedLink(context, '/api/expenses/documents/zip/',
                params: {'ids': selected.join(',')}),
            icon: const Icon(Icons.folder_zip_outlined, size: 18),
            label: const Text('Download documents (ZIP)'),
          ),
          IconButton(
              tooltip: 'Clear selection',
              onPressed: () => setState(selected.clear),
              icon: const Icon(Icons.close_rounded, size: 18)),
        ]),
      );

  Widget _tile(Map<String, dynamic> e) {
    final id = e['id'] as int;
    final c = catOf('${e['category']}');
    final docs = (e['document_count'] as num?)?.toInt() ?? 0;
    final hasLegacy = e['receipt'] != null;
    final missing = docs == 0 && !hasLegacy && needsInvoice('${e['category']}');
    final vendor = '${e['vendor_name'] ?? ''}';
    final sub = [
      if (vendor.isNotEmpty) vendor else c.label,
      '${e['payment_method_label'] ?? e['payment_method']}',
      if (e['project_name'] != null) '${e['project_name']}',
    ].join('  •  ');
    final isSel = selected.contains(id);

    return InkWell(
      onTap: () => selected.isNotEmpty
          ? setState(() => isSel ? selected.remove(id) : selected.add(id))
          : _openDetail(e),
      onLongPress: () => setState(() => isSel ? selected.remove(id) : selected.add(id)),
      child: Container(
        color: isSel ? const Color(0xFFEAF1FF) : null,
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        child: Row(children: [
          isSel
              ? const SizedBox(width: 38, height: 38, child: Icon(Icons.check_circle_rounded, color: kAccent))
              : Container(
                  width: 38,
                  height: 38,
                  decoration: BoxDecoration(color: c.color.withValues(alpha: 0.13), borderRadius: BorderRadius.circular(10)),
                  child: Icon(c.icon, color: c.color, size: 19),
                ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${e['title']}', maxLines: 1, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14.5, color: kInk)),
              const SizedBox(height: 1),
              Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: kMuted, fontSize: 12)),
              const SizedBox(height: 4),
              Wrap(spacing: 5, runSpacing: 3, children: [
                if ('${e['vendor_gstin'] ?? ''}'.isNotEmpty) const Pill('GST', kAccent),
                if (docs > 0) Pill('$docs file${docs == 1 ? '' : 's'}', kOk, icon: Icons.attach_file_rounded),
                if (missing) const Pill('No invoice', kWarn, icon: Icons.warning_amber_rounded),
                if (e['recurring_source'] != null) const Pill('Recurring', kMuted, icon: Icons.repeat_rounded),
              ]),
            ]),
          ),
          const SizedBox(width: 8),
          Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Text(fmtMoney(numOf(e['amount'])), style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14.5, color: kInk)),
            const SizedBox(height: 2),
            Text(fmtDate('${e['date']}'), style: const TextStyle(fontSize: 11, color: kMuted)),
          ]),
        ]),
      ),
    );
  }
}

// ================================================================== filters

class _FilterSheet extends StatefulWidget {
  final Map<String, String> initial;
  final List<Map<String, dynamic>> projects;
  const _FilterSheet({required this.initial, required this.projects});
  @override
  State<_FilterSheet> createState() => _FilterSheetState();
}

class _FilterSheetState extends State<_FilterSheet> {
  late Map<String, String> f = {...widget.initial};
  late final _min = TextEditingController(text: f['min_amount'] ?? '');
  late final _max = TextEditingController(text: f['max_amount'] ?? '');

  @override
  void dispose() {
    _min.dispose();
    _max.dispose();
    super.dispose();
  }

  Future<void> _pick(String key) async {
    final now = DateTime.now();
    final d = await showDatePicker(
      context: context,
      initialDate: DateTime.tryParse(f[key] ?? '') ?? now,
      firstDate: DateTime(now.year - 6),
      lastDate: DateTime(now.year + 1),
    );
    if (d != null) setState(() => f[key] = isoDate(d));
  }

  Widget _dateField(String key, String label) => Expanded(
        child: InkWell(
          onTap: () => _pick(key),
          child: InputDecorator(
            decoration: fieldDeco(label, suffix: f[key] == null
                ? const Icon(Icons.calendar_today_rounded, size: 16)
                : IconButton(icon: const Icon(Icons.close_rounded, size: 16), onPressed: () => setState(() => f.remove(key)))),
            child: Text(f[key] == null ? 'Any' : fmtDate(f[key]!)),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final cats = ExpenseMeta.instance.all.isEmpty
        ? expenseCats.map((c) => {'key': c.key, 'label': c.label}).toList()
        : ExpenseMeta.instance.all;
    return Padding(
      padding: EdgeInsets.fromLTRB(18, 0, 18, MediaQuery.of(context).viewInsets.bottom + 16),
      child: Constrained(
        maxWidth: 640,
        child: SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            const Text('Filter expenses', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: kInk)),
            const SizedBox(height: 14),
            DropdownButtonFormField<String?>(
              initialValue: f['category'],
              isExpanded: true,
              decoration: fieldDeco('Category'),
              items: [
                const DropdownMenuItem<String?>(value: null, child: Text('All categories')),
                for (final c in cats) DropdownMenuItem<String?>(value: '${c['key']}', child: Text('${c['label']}')),
              ],
              onChanged: (v) => setState(() => v == null ? f.remove('category') : f['category'] = v),
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String?>(
              initialValue: f['payment_method'],
              isExpanded: true,
              decoration: fieldDeco('Payment method'),
              items: [
                const DropdownMenuItem<String?>(value: null, child: Text('Any method')),
                for (final o in paymentOpts) DropdownMenuItem<String?>(value: o.value as String, child: Text(o.label)),
              ],
              onChanged: (v) => setState(() => v == null ? f.remove('payment_method') : f['payment_method'] = v),
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String?>(
              initialValue: f['project'],
              isExpanded: true,
              decoration: fieldDeco('Project'),
              items: [
                const DropdownMenuItem<String?>(value: null, child: Text('All projects')),
                for (final p in widget.projects)
                  DropdownMenuItem<String?>(value: '${p['id']}', child: Text('${p['name']}', overflow: TextOverflow.ellipsis)),
              ],
              onChanged: (v) => setState(() => v == null ? f.remove('project') : f['project'] = v),
            ),
            const SizedBox(height: 12),
            Row(children: [_dateField('from', 'From date'), const SizedBox(width: 10), _dateField('to', 'To date')]),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(child: TextField(controller: _min, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: fieldDeco('Min amount', prefix: '₹ '))),
              const SizedBox(width: 10),
              Expanded(child: TextField(controller: _max, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: fieldDeco('Max amount', prefix: '₹ '))),
            ]),
            const SizedBox(height: 14),
            Wrap(spacing: 8, children: [
              ChoiceChip(
                label: const Text('Has documents'),
                selected: f['has_document'] == 'true',
                onSelected: (s) => setState(() => s ? f['has_document'] = 'true' : f.remove('has_document')),
              ),
              ChoiceChip(
                label: const Text('No documents'),
                selected: f['has_document'] == 'false',
                onSelected: (s) => setState(() => s ? f['has_document'] = 'false' : f.remove('has_document')),
              ),
              ChoiceChip(
                label: const Text('Missing invoice'),
                selected: f['missing_invoice'] == 'true',
                onSelected: (s) => setState(() => s ? f['missing_invoice'] = 'true' : f.remove('missing_invoice')),
              ),
            ]),
            const SizedBox(height: 18),
            Row(children: [
              TextButton(onPressed: () => Navigator.pop(context, <String, String>{}), child: const Text('Clear all')),
              const Spacer(),
              FilledButton(
                onPressed: () {
                  final out = {...f};
                  _min.text.trim().isEmpty ? out.remove('min_amount') : out['min_amount'] = _min.text.trim();
                  _max.text.trim().isEmpty ? out.remove('max_amount') : out['max_amount'] = _max.text.trim();
                  Navigator.pop(context, out);
                },
                child: const Text('Apply filters'),
              ),
            ]),
          ]),
        ),
      ),
    );
  }
}

// ================================================================== detail

class _ExpenseDetail extends StatefulWidget {
  final int expenseId;
  final List<Map<String, dynamic>> projects;
  const _ExpenseDetail({required this.expenseId, required this.projects});
  @override
  State<_ExpenseDetail> createState() => _ExpenseDetailState();
}

class _ExpenseDetailState extends State<_ExpenseDetail> {
  Map<String, dynamic>? e;
  List<Map<String, dynamic>> docs = [];
  List<Map<String, dynamic>> history = [];
  String? error;
  bool loading = true;
  bool busy = false;

  String get _id => '${widget.expenseId}';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await Future.wait<dynamic>([
        Api.instance.get('/api/expenses/$_id/'),
        Api.instance.get('/api/expenses/documents/', query: {'expense': _id}),
        Api.instance.get('/api/expenses/audit/', query: {'expense': _id}),
      ]);
      if (!mounted) return;
      setState(() {
        e = asMap(r[0]);
        docs = asMapList(r[1]);
        history = asMapList(r[2]);
        loading = false;
        error = null;
      });
    } on ApiException catch (ex) {
      if (mounted) setState(() {
            error = ex.message;
            loading = false;
          });
    }
  }

  Future<void> _addFiles() async {
    final files = await pickDocuments(context);
    if (files.isEmpty || !mounted) return;
    setState(() => busy = true);
    final r = await uploadDocs(context, files, fields: {'expense': _id});
    if (!mounted) return;
    setState(() => busy = false);
    if (r != null) {
      snack(context, '${r.length} file${r.length == 1 ? '' : 's'} attached.', error: false);
      _load();
    }
  }

  Future<void> _replace(Map<String, dynamic> d) async {
    final files = await pickDocuments(context, multiple: false);
    if (files.isEmpty || !mounted) return;
    setState(() => busy = true);
    try {
      await Api.instance.upload('/api/expenses/documents/${d['id']}/', method: 'PATCH', files: files);
      if (mounted) snack(context, 'Document replaced.', error: false);
      await _load();
    } on ApiException catch (ex) {
      if (mounted) snack(context, ex.message);
    }
    if (mounted) setState(() => busy = false);
  }

  Future<void> _deleteDoc(Map<String, dynamic> d) async {
    if (!await confirm(context, 'Delete document', 'Delete "${d['original_name']}" permanently?')) return;
    if (!mounted) return;
    if (await guarded(context, () => Api.instance.delete('/api/expenses/documents/${d['id']}/'))) {
      if (mounted) snack(context, 'Document deleted.', error: false);
      _load();
    }
  }

  Future<void> _edit() async {
    final saved = await showExpenseForm(context, expense: e, projects: widget.projects);
    if (saved) {
      _load();
    }
  }

  Future<void> _delete() async {
    final x = e!;
    if (!await confirm(context, 'Delete expense',
        'Delete "${x['title']}" (${fmtMoney(numOf(x['amount']))}) and its ${docs.length} attached file(s)? This cannot be undone.')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(context, () => Api.instance.delete('/api/expenses/$_id/'))) {
      if (mounted) Navigator.pop(context, true);
    }
  }

  Widget _kv(String k, String? v) => (v == null || v.isEmpty)
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.symmetric(vertical: 3),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SizedBox(width: 104, child: Text(k, style: const TextStyle(color: kMuted, fontSize: 12.5))),
            Expanded(child: Text(v, style: const TextStyle(color: kInk, fontSize: 13.5, fontWeight: FontWeight.w500))),
          ]),
        );

  String? _money(dynamic v) => v == null ? null : fmtMoney(numOf(v));

  @override
  Widget build(BuildContext context) {
    return Constrained(
      maxWidth: 720,
      child: loading
          ? const SizedBox(height: 240, child: LoadingView())
          : error != null
              ? SizedBox(height: 240, child: ErrorView(error!, onRetry: _load))
              : _content(),
    );
  }

  Widget _content() {
    final x = e!;
    final c = catOf('${x['category']}');
    final hasGst = '${x['vendor_gstin'] ?? ''}'.isNotEmpty || x['taxable_amount'] != null || x['cgst'] != null || x['igst'] != null;
    final legacy = x['receipt'] != null && docs.isEmpty;
    final missing = docs.isEmpty && x['receipt'] == null && needsInvoice('${x['category']}');

    return ListView(
      shrinkWrap: true,
      padding: const EdgeInsets.fromLTRB(18, 0, 18, 22),
      children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Container(
            width: 42,
            height: 42,
            decoration: BoxDecoration(color: c.color.withValues(alpha: 0.13), borderRadius: BorderRadius.circular(11)),
            child: Icon(c.icon, color: c.color),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${x['title']}', style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800, color: kInk)),
              Text('${c.label}  •  ${fmtDate('${x['date']}')}', style: const TextStyle(color: kMuted, fontSize: 12.5)),
            ]),
          ),
          Text(fmtMoney(numOf(x['amount'])), style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w800, color: kInk)),
        ]),
        if (missing)
          Container(
            margin: const EdgeInsets.only(top: 12),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(color: const Color(0xFFFFF4E0), borderRadius: BorderRadius.circular(10)),
            child: const Row(children: [
              Icon(Icons.warning_amber_rounded, color: kWarn, size: 18),
              SizedBox(width: 8),
              Expanded(child: Text('No invoice attached. Add one to keep your books audit-ready.', style: TextStyle(fontSize: 12.5))),
            ]),
          ),
        const SizedBox(height: 14),
        Panel(title: 'Details', child: Column(children: [
          _kv('Paid via', '${x['payment_method_label'] ?? ''}'),
          _kv('Project', x['project_name'] as String?),
          _kv('Added by', x['created_by_name'] as String?),
          _kv('Recurring', x['recurring_source_title'] as String?),
          _kv('Notes', '${x['notes'] ?? ''}'),
        ])),
        if (hasGst) ...[
          const SizedBox(height: 10),
          Panel(title: 'GST invoice', child: Column(children: [
            _kv('Vendor', '${x['vendor_name'] ?? ''}'),
            _kv('Invoice no', '${x['invoice_number'] ?? ''}'),
            _kv('Invoice date', x['invoice_date'] == null ? null : fmtDate('${x['invoice_date']}')),
            _kv('GSTIN', '${x['vendor_gstin'] ?? ''}'),
            _kv('Taxable amount', _money(x['taxable_amount'])),
            _kv('CGST', _money(x['cgst'])),
            _kv('SGST', _money(x['sgst'])),
            _kv('IGST', _money(x['igst'])),
          ])),
        ],
        const SizedBox(height: 10),
        Panel(
          title: 'Documents (${docs.length})',
          trailing: busy
              ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
              : TextButton.icon(onPressed: _addFiles, icon: const Icon(Icons.upload_file_rounded, size: 18), label: const Text('Add')),
          child: Column(children: [
            if (docs.isEmpty && !legacy)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 6),
                child: Text('No documents attached.', style: TextStyle(color: kMuted, fontSize: 13)),
              ),
            if (legacy)
              ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.receipt_outlined, color: kMuted),
                title: const Text('Legacy receipt'),
                subtitle: const Text('Uploaded before document management'),
                trailing: IconButton(
                    tooltip: 'Open',
                    icon: const Icon(Icons.open_in_new_rounded),
                    onPressed: () => openSignedLink(context, '/api/expenses/$_id/receipt/')),
              ),
            for (final d in docs) _docRow(d),
          ]),
        ),
        const SizedBox(height: 10),
        Panel(
          title: 'History',
          child: history.isEmpty
              ? const Text('No recorded activity.', style: TextStyle(color: kMuted, fontSize: 13))
              : Column(children: [
                  for (final h in history.take(15))
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 5),
                      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        const Padding(padding: EdgeInsets.only(top: 3), child: Icon(Icons.circle, size: 7, color: kAccent)),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Text('${h['summary']}', style: const TextStyle(fontSize: 13, color: kInk)),
                            Text('${h['actor_name']}  •  ${fmtDateTimeShort(h['created_at'])}',
                                style: const TextStyle(fontSize: 11, color: kMuted)),
                          ]),
                        ),
                      ]),
                    ),
                ]),
        ),
        const SizedBox(height: 16),
        Row(children: [
          OutlinedButton.icon(
            onPressed: _delete,
            style: OutlinedButton.styleFrom(foregroundColor: kBad),
            icon: const Icon(Icons.delete_outline_rounded),
            label: const Text('Delete'),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: FilledButton.icon(
              onPressed: _edit,
              icon: const Icon(Icons.edit_outlined),
              label: const Text('Edit expense'),
            ),
          ),
        ]),
      ],
    );
  }

  Widget _docRow(Map<String, dynamic> d) {
    final ct = '${d['content_type']}';
    return ListTile(
      dense: true,
      contentPadding: EdgeInsets.zero,
      leading: Icon(docIcon(ct), color: docColor(ct)),
      title: Text('${d['original_name']}', maxLines: 1, overflow: TextOverflow.ellipsis),
      subtitle: Text('${d['doc_type_label']}  •  ${fmtBytes(numOf(d['size']))}', style: const TextStyle(fontSize: 11.5)),
      onTap: () => showDocumentPreview(context, d),
      trailing: PopupMenuButton<String>(
        onSelected: (v) {
          switch (v) {
            case 'preview':
              showDocumentPreview(context, d);
            case 'download':
              openSignedLink(context, '/api/expenses/documents/${d['id']}/file/', params: {'download': '1'});
            case 'replace':
              _replace(d);
            case 'delete':
              _deleteDoc(d);
          }
        },
        itemBuilder: (_) => const [
          PopupMenuItem(value: 'preview', child: Text('Preview')),
          PopupMenuItem(value: 'download', child: Text('Download')),
          PopupMenuItem(value: 'replace', child: Text('Replace file')),
          PopupMenuItem(value: 'delete', child: Text('Delete', style: TextStyle(color: kBad))),
        ],
      ),
    );
  }
}

// ==================================================================== form

/// Bottom-sheet add / edit form. Returns true when saved.
Future<bool> showExpenseForm(
  BuildContext context, {
  Map<String, dynamic>? expense,
  required List<Map<String, dynamic>> projects,
}) async {
  try {
    await ExpenseMeta.instance.load();
  } on ApiException {
    // fall back to the built-in categories
  }
  if (!context.mounted) return false;
  final saved = await showModalBottomSheet<bool>(
    context: context,
    isScrollControlled: true,
    showDragHandle: true,
    useSafeArea: true,
    builder: (_) => _ExpenseForm(expense: expense, projects: projects),
  );
  return saved ?? false;
}

final RegExp _gstinFormat = RegExp(r'^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');

class _ExpenseForm extends StatefulWidget {
  final Map<String, dynamic>? expense;
  final List<Map<String, dynamic>> projects;
  const _ExpenseForm({required this.expense, required this.projects});
  @override
  State<_ExpenseForm> createState() => _ExpenseFormState();
}

class _ExpenseFormState extends State<_ExpenseForm> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _amount, _title, _notes, _vendor, _invNo, _gstin, _taxable, _cgst, _sgst, _igst;
  late String _category, _payment, _date;
  String? _invDate;
  int? _project;
  bool _showGst = false;
  bool _interState = false;
  bool _busy = false;
  bool _scanning = false;
  String? _error;
  final List<UploadFile> _newFiles = [];
  List<String> _scanWarnings = [];
  List<Map<String, dynamic>> _dupes = [];
  Timer? _dupTimer;

  bool get _editing => widget.expense != null;

  List<Map<String, dynamic>> get _cats {
    final a = ExpenseMeta.instance.active;
    final current = widget.expense?['category']?.toString();
    final base = a.isEmpty ? expenseCats.map((c) => {'key': c.key, 'label': c.label}).toList() : a;
    // keep an inactive legacy category selectable on an existing expense
    if (current != null && !base.any((c) => c['key'] == current)) {
      return [...base, {'key': current, 'label': catOf(current).label}];
    }
    return base;
  }

  String _plain(dynamic v) => v == null ? '' : numOf(v).toString().replaceAll(RegExp(r'\.0+$'), '');

  @override
  void initState() {
    super.initState();
    final e = widget.expense;
    _amount = TextEditingController(text: e == null ? '' : _plain(e['amount']));
    _title = TextEditingController(text: e?['title']?.toString() ?? '');
    _notes = TextEditingController(text: e?['notes']?.toString() ?? '');
    _vendor = TextEditingController(text: e?['vendor_name']?.toString() ?? '');
    _invNo = TextEditingController(text: e?['invoice_number']?.toString() ?? '');
    _gstin = TextEditingController(text: e?['vendor_gstin']?.toString() ?? '');
    _taxable = TextEditingController(text: _plain(e?['taxable_amount']));
    _cgst = TextEditingController(text: _plain(e?['cgst']));
    _sgst = TextEditingController(text: _plain(e?['sgst']));
    _igst = TextEditingController(text: _plain(e?['igst']));
    _category = e?['category']?.toString() ?? 'OTHER';
    _payment = e?['payment_method']?.toString() ?? 'CASH';
    _date = e?['date']?.toString() ?? todayStr();
    _invDate = e?['invoice_date']?.toString();
    final p = e?['project'];
    _project = widget.projects.any((x) => x['id'] == p) ? p as int : null;
    _interState = numOf(e?['igst']) > 0;
    _showGst = e != null &&
        ('${e['vendor_gstin'] ?? ''}'.isNotEmpty || e['taxable_amount'] != null || '${e['invoice_number'] ?? ''}'.isNotEmpty);
  }

  @override
  void dispose() {
    _dupTimer?.cancel();
    for (final c in [_amount, _title, _notes, _vendor, _invNo, _gstin, _taxable, _cgst, _sgst, _igst]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _pickDate({required bool invoice}) async {
    final now = DateTime.now();
    final initial = DateTime.tryParse((invoice ? _invDate : _date) ?? '') ?? now;
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(now.year - 6),
      lastDate: DateTime(now.year + 1),
    );
    if (picked != null) setState(() => invoice ? _invDate = isoDate(picked) : _date = isoDate(picked));
  }

  // ---- live duplicate warning
  void _scheduleDupCheck() {
    _dupTimer?.cancel();
    _dupTimer = Timer(const Duration(milliseconds: 600), () async {
      if (_invNo.text.trim().isEmpty) {
        if (mounted && _dupes.isNotEmpty) setState(() => _dupes = []);
        return;
      }
      try {
        final r = asMap(await Api.instance.get('/api/expenses/check-duplicate/', query: {
          'invoice_number': _invNo.text.trim(),
          'vendor_gstin': _gstin.text.trim().toUpperCase(),
          'vendor_name': _vendor.text.trim(),
          if (_editing) 'exclude': '${widget.expense!['id']}',
        }));
        if (mounted) setState(() => _dupes = asMapList(r['duplicates']));
      } on ApiException {
        // advisory only - the server re-checks on save
      }
    });
  }

  // ---- invoice scan (OCR)
  Future<void> _scan() async {
    final files = await pickDocuments(context, multiple: false);
    if (files.isEmpty || !mounted) return;
    setState(() {
      _scanning = true;
      _error = null;
    });
    try {
      final r = asMap(await Api.instance.upload('/api/expenses/documents/extract/', files: files));
      if (!mounted) return;
      if (r['available'] == false || r['has_text'] == false) {
        setState(() => _scanning = false);
        snack(context, '${r['detail']}'.isEmpty ? 'Nothing could be read from this file.' : '${r['detail']}');
        // still useful: keep the file as the attachment
        _addFile(files.first);
        return;
      }
      final f = asMap(r['fields']);
      setState(() {
        _showGst = true;
        if (f['vendor_name'] != null) _vendor.text = '${f['vendor_name']}';
        if (f['vendor_gstin'] != null) _gstin.text = '${f['vendor_gstin']}';
        if (f['invoice_number'] != null) _invNo.text = '${f['invoice_number']}';
        if (f['invoice_date'] != null) {
          _invDate = '${f['invoice_date']}';
          if (!_editing) _date = '${f['invoice_date']}';
        }
        if (f['amount'] != null) _amount.text = _plain(f['amount']);
        if (f['taxable_amount'] != null) _taxable.text = _plain(f['taxable_amount']);
        if (f['cgst'] != null) _cgst.text = _plain(f['cgst']);
        if (f['sgst'] != null) _sgst.text = _plain(f['sgst']);
        if (f['igst'] != null) {
          _igst.text = _plain(f['igst']);
          _interState = true;
        }
        if (_title.text.trim().isEmpty && f['vendor_name'] != null) _title.text = '${f['vendor_name']}';
        _scanWarnings = [for (final w in (r['warnings'] as List? ?? [])) '$w'];
        _dupes = asMapList(r['duplicates']).where((d) => d['expense_id'] != null).toList();
        _scanning = false;
      });
      _addFile(files.first);
      snack(context, 'Invoice read. Please review the details before saving.', error: false);
    } on ApiException catch (e) {
      if (mounted) {
        setState(() => _scanning = false);
        snack(context, e.message);
      }
    }
  }

  void _addFile(UploadFile f) {
    if (!_newFiles.any((x) => x.name == f.name && x.bytes.length == f.bytes.length)) {
      setState(() => _newFiles.add(f));
    }
  }

  Future<void> _attach() async {
    final files = await pickDocuments(context);
    for (final f in files) {
      _addFile(f);
    }
  }

  // ---- save
  String? _decOrNull(TextEditingController c) => c.text.trim().isEmpty ? null : c.text.trim();

  Map<String, dynamic> _body() => {
        'title': _title.text.trim(),
        'amount': _amount.text.trim(),
        'category': _category,
        'payment_method': _payment,
        'date': _date,
        'notes': _notes.text.trim(),
        'project': _project,
        'vendor_name': _vendor.text.trim(),
        'invoice_number': _invNo.text.trim(),
        'invoice_date': _invDate,
        'vendor_gstin': _gstin.text.trim().toUpperCase(),
        'taxable_amount': _decOrNull(_taxable),
        'cgst': _interState ? null : _decOrNull(_cgst),
        'sgst': _interState ? null : _decOrNull(_sgst),
        'igst': _interState ? _decOrNull(_igst) : null,
      };

  Future<dynamic> _send(Map<String, dynamic> body) => _editing
      ? Api.instance.patch('/api/expenses/${widget.expense!['id']}/', body)
      : Api.instance.post('/api/expenses/', body);

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      dynamic r;
      try {
        r = await _send(_body());
      } on ApiException catch (e) {
        if (e.status == 409 && asMap(e.data)['code'] == 'duplicate_invoice') {
          final d = asMapList(asMap(e.data)['duplicates']);
          final first = d.isEmpty ? null : d.first;
          if (!mounted) return;
          final keep = await confirm(
              context,
              'Duplicate invoice',
              first == null
                  ? 'This invoice already exists. Save it anyway?'
                  : 'Invoice ${first['invoice_number']} from this vendor is already recorded as "${first['title']}" '
                      '(${fmtMoney(numOf(first['amount']))}, ${fmtDate('${first['date']}')}).\n\nSave it anyway?');
          if (!keep) {
            if (mounted) setState(() => _busy = false);
            return;
          }
          r = await _send({..._body(), 'allow_duplicate': true});
        } else {
          rethrow;
        }
      }
      final id = asMap(r)['id'];
      if (_newFiles.isNotEmpty && id != null) {
        if (!mounted) return;
        final up = await uploadDocs(context, _newFiles, fields: {'expense': '$id'});
        if (up == null && mounted) {
          snack(context, 'Expense saved, but the attachments could not be uploaded. Add them from the expense.');
        }
      }
      if (mounted) {
        snack(context, _editing ? 'Expense updated.' : 'Expense added.', error: false);
        Navigator.pop(context, true);
      }
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.message;
        });
      }
    }
  }

  // ---- ui
  Widget _label(String t) => Padding(
        padding: const EdgeInsets.only(top: 16, bottom: 8),
        child: Text(t, style: const TextStyle(fontWeight: FontWeight.w700, color: kMuted, fontSize: 12.5)),
      );

  Widget _money(TextEditingController c, String label, {bool required = false}) => TextFormField(
        controller: c,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'^\d*\.?\d{0,2}'))],
        decoration: fieldDeco(label, prefix: '₹ '),
        validator: required
            ? (v) {
                final n = double.tryParse((v ?? '').trim());
                return n == null || n <= 0 ? 'Enter an amount above 0' : null;
              }
            : null,
      );

  void _autoTax() {
    final total = double.tryParse(_amount.text.trim());
    final taxable = double.tryParse(_taxable.text.trim());
    if (total == null || taxable == null || total <= taxable) {
      snack(context, 'Enter the total amount and a smaller taxable amount first.');
      return;
    }
    final tax = total - taxable;
    setState(() {
      if (_interState) {
        _igst.text = tax.toStringAsFixed(2);
      } else {
        _cgst.text = (tax / 2).toStringAsFixed(2);
        _sgst.text = (tax / 2).toStringAsFixed(2);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final bottom = MediaQuery.of(context).viewInsets.bottom;
    final cat = catOf(_category);
    final strongDup = _dupes.any((d) => d['strength'] == 'STRONG');

    return Padding(
      padding: EdgeInsets.fromLTRB(18, 0, 18, bottom + 14),
      child: Constrained(
        maxWidth: 680,
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(
                  child: Text(_editing ? 'Edit expense' : 'New expense',
                      style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w800, color: kInk)),
                ),
                OutlinedButton.icon(
                  onPressed: _scanning || _busy ? null : _scan,
                  icon: _scanning
                      ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.document_scanner_outlined, size: 18),
                  label: Text(_scanning ? 'Reading...' : 'Scan invoice'),
                ),
              ]),
              const SizedBox(height: 6),
              TextFormField(
                controller: _amount,
                autofocus: !_editing,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'^\d*\.?\d{0,2}'))],
                style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w800),
                decoration: InputDecoration(
                  prefixText: '₹ ',
                  prefixStyle: TextStyle(fontSize: 28, fontWeight: FontWeight.w800, color: cat.color),
                  hintText: '0',
                  border: InputBorder.none,
                  enabledBorder: InputBorder.none,
                  focusedBorder: InputBorder.none,
                ),
                validator: (v) {
                  final n = double.tryParse((v ?? '').trim());
                  return n == null || n <= 0 ? 'Enter an amount above 0' : null;
                },
              ),
              TextFormField(
                controller: _title,
                textCapitalization: TextCapitalization.sentences,
                decoration: fieldDeco('Title', hint: 'e.g. Office rent, Laptop purchase'),
                validator: (v) => (v ?? '').trim().isEmpty ? 'Title is required' : null,
              ),
              _label('Category'),
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final c in _cats)
                  ChoiceChip(
                    avatar: Icon(catOf('${c['key']}').icon, size: 16, color: _category == c['key'] ? null : catOf('${c['key']}').color),
                    label: Text('${c['label']}'),
                    selected: _category == c['key'],
                    onSelected: (_) => setState(() => _category = '${c['key']}'),
                  ),
              ]),
              _label('Paid via'),
              Wrap(spacing: 8, runSpacing: 8, children: [
                for (final o in paymentOpts)
                  ChoiceChip(
                    label: Text(o.label),
                    selected: _payment == o.value,
                    onSelected: (_) => setState(() => _payment = o.value as String),
                  ),
              ]),
              const SizedBox(height: 16),
              Row(children: [
                Expanded(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(10),
                    onTap: () => _pickDate(invoice: false),
                    child: InputDecorator(
                      decoration: fieldDeco('Date', suffix: const Icon(Icons.calendar_today_rounded, size: 16)),
                      child: Text(fmtDate(_date)),
                    ),
                  ),
                ),
                if (widget.projects.isNotEmpty) ...[
                  const SizedBox(width: 10),
                  Expanded(
                    child: DropdownButtonFormField<int?>(
                      initialValue: _project,
                      isExpanded: true,
                      decoration: fieldDeco('Project'),
                      items: [
                        const DropdownMenuItem<int?>(value: null, child: Text('No project')),
                        for (final p in widget.projects)
                          DropdownMenuItem<int?>(value: p['id'] as int, child: Text('${p['name']}', overflow: TextOverflow.ellipsis)),
                      ],
                      onChanged: (v) => setState(() => _project = v),
                    ),
                  ),
                ],
              ]),
              const SizedBox(height: 14),
              TextFormField(
                controller: _notes,
                minLines: 1,
                maxLines: 3,
                textCapitalization: TextCapitalization.sentences,
                decoration: fieldDeco('Notes (optional)'),
              ),
              const SizedBox(height: 10),
              _gstSection(strongDup),
              _label('Attachments'),
              _attachments(),
              if (_error != null) ...[
                const SizedBox(height: 12),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(color: Colors.red.shade50, borderRadius: BorderRadius.circular(10)),
                  child: Text(_error!, style: TextStyle(color: Colors.red.shade900)),
                ),
              ],
              const SizedBox(height: 18),
              FilledButton(
                onPressed: _busy ? null : _save,
                style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(50)),
                child: _busy
                    ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white))
                    : Text(_editing ? 'Save changes' : 'Add expense', style: const TextStyle(fontSize: 15.5)),
              ),
            ]),
          ),
        ),
      ),
    );
  }

  Widget _gstSection(bool strongDup) {
    return Container(
      decoration: BoxDecoration(border: Border.all(color: kBorder), borderRadius: BorderRadius.circular(12)),
      child: Column(children: [
        InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: () => setState(() => _showGst = !_showGst),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            child: Row(children: [
              const Icon(Icons.receipt_long_outlined, size: 18, color: kBrand),
              const SizedBox(width: 8),
              const Expanded(child: Text('GST invoice details', style: TextStyle(fontWeight: FontWeight.w700, color: kInk))),
              Text(_showGst ? 'Hide' : 'Optional', style: const TextStyle(color: kMuted, fontSize: 12)),
              Icon(_showGst ? Icons.expand_less_rounded : Icons.expand_more_rounded, color: kMuted),
            ]),
          ),
        ),
        if (_showGst)
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (_scanWarnings.isNotEmpty)
                Container(
                  width: double.infinity,
                  margin: const EdgeInsets.only(bottom: 10),
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(color: const Color(0xFFFFF4E0), borderRadius: BorderRadius.circular(10)),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    for (final w in _scanWarnings)
                      Text('• $w', style: const TextStyle(fontSize: 12.5, color: Color(0xFF7A4B00))),
                  ]),
                ),
              TextFormField(
                controller: _vendor,
                textCapitalization: TextCapitalization.words,
                onChanged: (_) => _scheduleDupCheck(),
                decoration: fieldDeco('Vendor name'),
              ),
              const SizedBox(height: 10),
              Row(children: [
                Expanded(
                  child: TextFormField(
                    controller: _invNo,
                    onChanged: (_) => _scheduleDupCheck(),
                    decoration: fieldDeco('Invoice no'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(10),
                    onTap: () => _pickDate(invoice: true),
                    child: InputDecorator(
                      decoration: fieldDeco('Invoice date', suffix: _invDate == null
                          ? const Icon(Icons.calendar_today_rounded, size: 16)
                          : IconButton(icon: const Icon(Icons.close_rounded, size: 16), onPressed: () => setState(() => _invDate = null))),
                      child: Text(_invDate == null ? 'Not set' : fmtDate(_invDate!)),
                    ),
                  ),
                ),
              ]),
              const SizedBox(height: 10),
              TextFormField(
                controller: _gstin,
                textCapitalization: TextCapitalization.characters,
                maxLength: 15,
                inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9A-Za-z]'))],
                onChanged: (_) => _scheduleDupCheck(),
                decoration: fieldDeco('Vendor GSTIN').copyWith(counterText: ''),
                validator: (v) {
                  final s = (v ?? '').trim().toUpperCase();
                  if (s.isEmpty) return null;
                  return _gstinFormat.hasMatch(s) ? null : 'GSTIN must be 15 characters, e.g. 27AAPFU0939F1ZV';
                },
              ),
              if (_dupes.isNotEmpty)
                Container(
                  width: double.infinity,
                  margin: const EdgeInsets.only(bottom: 10),
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: strongDup ? const Color(0xFFFDECEC) : const Color(0xFFFFF4E0),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(strongDup ? 'Duplicate invoice detected' : 'Possible duplicate',
                        style: TextStyle(fontWeight: FontWeight.w800, color: strongDup ? kBad : kWarn, fontSize: 13)),
                    for (final d in _dupes.take(3))
                      Text(
                          '${d['title'] ?? d['name'] ?? 'Existing record'}'
                          '${d['amount'] != null ? '  •  ${fmtMoney(numOf(d['amount']))}' : ''}'
                          '${d['date'] != null ? '  •  ${fmtDate('${d['date']}')}' : ''}\n${d['reason']}',
                          style: const TextStyle(fontSize: 12)),
                  ]),
                ),
              const SizedBox(height: 4),
              SegmentedButton<bool>(
                showSelectedIcon: false,
                style: const ButtonStyle(visualDensity: VisualDensity.compact),
                segments: const [
                  ButtonSegment(value: false, label: Text('CGST + SGST')),
                  ButtonSegment(value: true, label: Text('IGST')),
                ],
                selected: {_interState},
                onSelectionChanged: (s) => setState(() => _interState = s.first),
              ),
              const SizedBox(height: 10),
              _money(_taxable, 'Taxable amount'),
              const SizedBox(height: 10),
              if (_interState)
                _money(_igst, 'IGST')
              else
                Row(children: [
                  Expanded(child: _money(_cgst, 'CGST')),
                  const SizedBox(width: 10),
                  Expanded(child: _money(_sgst, 'SGST')),
                ]),
              Align(
                alignment: Alignment.centerRight,
                child: TextButton.icon(
                  onPressed: _autoTax,
                  icon: const Icon(Icons.calculate_outlined, size: 17),
                  label: const Text('Fill tax from total'),
                ),
              ),
            ]),
          ),
      ]),
    );
  }

  Widget _attachments() => Wrap(spacing: 8, runSpacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
        for (var i = 0; i < _newFiles.length; i++)
          InputChip(
            avatar: const Icon(Icons.attach_file_rounded, size: 16),
            label: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 170),
              child: Text(_newFiles[i].name, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12)),
            ),
            onDeleted: () => setState(() => _newFiles.removeAt(i)),
            visualDensity: VisualDensity.compact,
          ),
        ActionChip(
          avatar: const Icon(Icons.add_rounded, size: 16),
          label: Text(_newFiles.isEmpty ? 'Add files' : 'Add more'),
          onPressed: _attach,
          visualDensity: VisualDensity.compact,
        ),
        if (_editing)
          const Text('Existing files are managed from the expense details.', style: TextStyle(fontSize: 11.5, color: kMuted)),
      ]);
}
