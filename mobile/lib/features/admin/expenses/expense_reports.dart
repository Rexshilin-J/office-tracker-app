import 'package:flutter/material.dart';

import '../../../core/api.dart';
import 'expense_common.dart';

/// Reports: choose a period/category/project, see what it covers, then export.
class ExpenseReports extends StatefulWidget {
  const ExpenseReports({super.key});
  @override
  State<ExpenseReports> createState() => _ExpenseReportsState();
}

class _ExpenseReportsState extends State<ExpenseReports> with AutomaticKeepAliveClientMixin {
  String period = 'month'; // month | last | year | all | custom
  DateTime? from, to;
  String? category, project;
  List<Map<String, dynamic>> projects = [];
  int count = 0;
  double total = 0;
  List<int> docExpenseIds = [];
  bool loading = true;
  String? error;
  String? exporting;

  @override
  bool get wantKeepAlive => true;

  @override
  void initState() {
    super.initState();
    _boot();
  }

  Future<void> _boot() async {
    try {
      await ExpenseMeta.instance.load();
      projects = asMapList(await Api.instance.get('/api/projects/'));
    } on ApiException {
      // filters just fall back to defaults
    }
    _preview();
  }

  (DateTime?, DateTime?) _range() {
    final now = DateTime.now();
    switch (period) {
      case 'month':
        return (DateTime(now.year, now.month, 1), null);
      case 'last':
        return (DateTime(now.year, now.month - 1, 1), DateTime(now.year, now.month, 0));
      case 'year':
        return (DateTime(now.year, 1, 1), null);
      case 'custom':
        return (from, to);
    }
    return (null, null);
  }

  Map<String, String> _params() {
    final r = _range();
    return {
      if (r.$1 != null) 'from': isoDate(r.$1!),
      if (r.$2 != null) 'to': isoDate(r.$2!),
      if (category != null) 'category': category!,
      if (project != null) 'project': project!,
    };
  }

  Future<void> _preview() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final p = _params();
      final r = await Future.wait<dynamic>([
        Api.instance.get('/api/expenses/', query: {...p, 'page': '1', 'page_size': '1'}),
        Api.instance.get('/api/expenses/', query: {...p, 'has_document': 'true', 'page': '1', 'page_size': '100'}),
      ]);
      final a = asMap(r[0]);
      if (!mounted) return;
      setState(() {
        count = (a['count'] as num?)?.toInt() ?? 0;
        total = numOf(a['total_amount']);
        docExpenseIds = [for (final e in asMapList(asMap(r[1])['results'])) e['id'] as int];
        loading = false;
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

  Future<void> _pickCustom() async {
    final now = DateTime.now();
    final r = await showDateRangePicker(
      context: context,
      firstDate: DateTime(now.year - 6),
      lastDate: DateTime(now.year + 1),
      initialDateRange: from != null && to != null ? DateTimeRange(start: from!, end: to!) : null,
    );
    if (r != null) {
      from = r.start;
      to = r.end;
      period = 'custom';
      _preview();
    }
  }

  Future<void> _export(String fmt) async {
    setState(() => exporting = fmt);
    await openSignedLink(context, '/api/expenses/export/', params: {..._params(), 'format': fmt});
    if (mounted) setState(() => exporting = null);
  }

  Future<void> _zip() async {
    setState(() => exporting = 'zip');
    await openSignedLink(context, '/api/expenses/documents/zip/', params: {'ids': docExpenseIds.join(',')});
    if (mounted) setState(() => exporting = null);
  }

  Widget _btn(String fmt, String label, IconData icon) => OutlinedButton.icon(
        onPressed: loading || count == 0 || exporting != null ? null : () => _export(fmt),
        icon: exporting == fmt
            ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
            : Icon(icon, size: 18),
        label: Text(label),
      );

  @override
  Widget build(BuildContext context) {
    super.build(context);
    final cats = ExpenseMeta.instance.all.isEmpty
        ? expenseCats.map((c) => {'key': c.key, 'label': c.label}).toList()
        : ExpenseMeta.instance.all;
    return Constrained(
      maxWidth: 760,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 24),
        children: [
          Panel(
            title: 'Report scope',
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Wrap(spacing: 8, runSpacing: 6, children: [
                for (final o in const [('month', 'This month'), ('last', 'Last month'), ('year', 'This year'), ('all', 'All time')])
                  ChoiceChip(
                    label: Text(o.$2),
                    selected: period == o.$1,
                    onSelected: (_) {
                      period = o.$1;
                      _preview();
                    },
                  ),
                ChoiceChip(
                  avatar: const Icon(Icons.date_range_rounded, size: 16),
                  label: Text(period == 'custom' && from != null && to != null
                      ? '${fmtDate(isoDate(from!))} - ${fmtDate(isoDate(to!))}'
                      : 'Custom range'),
                  selected: period == 'custom',
                  onSelected: (_) => _pickCustom(),
                ),
              ]),
              const SizedBox(height: 14),
              Row(children: [
                Expanded(
                  child: DropdownButtonFormField<String?>(
                    initialValue: category,
                    isExpanded: true,
                    decoration: fieldDeco('Category'),
                    items: [
                      const DropdownMenuItem<String?>(value: null, child: Text('All categories')),
                      for (final c in cats) DropdownMenuItem<String?>(value: '${c['key']}', child: Text('${c['label']}')),
                    ],
                    onChanged: (v) {
                      category = v;
                      _preview();
                    },
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: DropdownButtonFormField<String?>(
                    initialValue: project,
                    isExpanded: true,
                    decoration: fieldDeco('Project'),
                    items: [
                      const DropdownMenuItem<String?>(value: null, child: Text('All projects')),
                      for (final p in projects)
                        DropdownMenuItem<String?>(value: '${p['id']}', child: Text('${p['name']}', overflow: TextOverflow.ellipsis)),
                    ],
                    onChanged: (v) {
                      project = v;
                      _preview();
                    },
                  ),
                ),
              ]),
            ]),
          ),
          const SizedBox(height: 12),
          Panel(
            title: 'Export',
            child: loading
                ? const LoadingView()
                : error != null
                    ? ErrorView(error!, onRetry: _preview)
                    : count == 0
                        ? const EmptyView(icon: Icons.insert_chart_outlined_rounded, title: 'Nothing to export', hint: 'No expenses match this scope. Widen the period or filters.')
                        : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Row(children: [
                              Text('$count expense${count == 1 ? '' : 's'}', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15, color: kInk)),
                              const SizedBox(width: 10),
                              Text(fmtMoney(total), style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15, color: kAccent)),
                            ]),
                            const SizedBox(height: 4),
                            const Text('Includes GST breakup, vendor, invoice number and document count.', style: TextStyle(fontSize: 12, color: kMuted)),
                            const SizedBox(height: 14),
                            Wrap(spacing: 8, runSpacing: 8, children: [
                              _btn('xlsx', 'Excel', Icons.grid_on_rounded),
                              _btn('csv', 'CSV', Icons.table_rows_outlined),
                              _btn('pdf', 'PDF', Icons.picture_as_pdf_outlined),
                            ]),
                            const Divider(height: 28),
                            Row(children: [
                              const Icon(Icons.folder_zip_outlined, color: kBrand),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Text(
                                    docExpenseIds.isEmpty
                                        ? 'No documents are attached to these expenses.'
                                        : 'Documents of ${docExpenseIds.length}${docExpenseIds.length >= 100 ? '+ (first 100)' : ''} expense${docExpenseIds.length == 1 ? '' : 's'}',
                                    style: const TextStyle(fontSize: 13, color: kInk)),
                              ),
                              FilledButton.tonalIcon(
                                onPressed: docExpenseIds.isEmpty || exporting != null ? null : _zip,
                                icon: exporting == 'zip'
                                    ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                                    : const Icon(Icons.download_rounded, size: 18),
                                label: const Text('ZIP'),
                              ),
                            ]),
                          ]),
          ),
        ],
      ),
    );
  }
}
