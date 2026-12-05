import 'dart:async';

import 'package:flutter/material.dart';

import '../../../core/api.dart';
import '../../../shared/ui.dart';
import 'expense_common.dart';

/// Document library: upload, preview, download, replace, link/unlink, delete,
/// and ZIP export of a selection. Files live in private server storage.
class ExpenseDocuments extends StatefulWidget {
  final ValueNotifier<int> refreshSignal;
  final VoidCallback onChanged;
  const ExpenseDocuments({super.key, required this.refreshSignal, required this.onChanged});

  @override
  State<ExpenseDocuments> createState() => _ExpenseDocumentsState();
}

class _ExpenseDocumentsState extends State<ExpenseDocuments> with AutomaticKeepAliveClientMixin {
  final _search = TextEditingController();
  Timer? _debounce;
  List<Map<String, dynamic>> docs = [];
  String kind = 'all'; // all | image | pdf | sheet | unlinked
  int page = 1, totalPages = 1, count = 0;
  bool loading = true, firstLoad = true, uploading = false;
  String? error;
  final Set<int> selected = {};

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
      final r = asMap(await Api.instance.get('/api/expenses/documents/', query: {
        if (kind == 'unlinked') 'unlinked': '1' else if (kind != 'all') 'kind': kind,
        if (_search.text.trim().isNotEmpty) 'q': _search.text.trim(),
        'page': '$page',
        'page_size': '20',
      }));
      if (!mounted) return;
      setState(() {
        docs = asMapList(r['results']);
        page = (r['page'] as num?)?.toInt() ?? 1;
        totalPages = (r['total_pages'] as num?)?.toInt() ?? 1;
        count = (r['count'] as num?)?.toInt() ?? 0;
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

  Future<void> _upload() async {
    final files = await pickDocuments(context);
    if (files.isEmpty || !mounted) return;
    setState(() => uploading = true);
    final r = await uploadDocs(context, files);
    if (!mounted) return;
    setState(() => uploading = false);
    if (r != null) {
      snack(context, '${r.length} document${r.length == 1 ? '' : 's'} uploaded.', error: false);
      widget.onChanged();
      page = 1;
      _load();
    }
  }

  Future<void> _replace(Map<String, dynamic> d) async {
    final files = await pickDocuments(context, multiple: false);
    if (files.isEmpty || !mounted) return;
    try {
      await Api.instance.upload('/api/expenses/documents/${d['id']}/', method: 'PATCH', files: files);
      if (mounted) {
        snack(context, 'Document replaced.', error: false);
        _load();
      }
    } on ApiException catch (e) {
      if (mounted) snack(context, e.message);
    }
  }

  Future<void> _delete(Map<String, dynamic> d) async {
    if (!await confirm(context, 'Delete document',
        'Delete "${d['original_name']}" permanently? This cannot be undone.')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(context, () => Api.instance.delete('/api/expenses/documents/${d['id']}/'))) {
      if (!mounted) return;
      snack(context, 'Document deleted.', error: false);
      selected.remove(d['id']);
      widget.onChanged();
      _load();
    }
  }

  Future<void> _link(Map<String, dynamic> d) async {
    final picked = await showDialog<Map<String, dynamic>>(context: context, builder: (_) => const _ExpensePicker());
    if (picked == null || !mounted) return;
    if (await guarded(context, () => Api.instance.patch('/api/expenses/documents/${d['id']}/', {'expense': picked['id']}))) {
      if (!mounted) return;
      snack(context, 'Linked to "${picked['title']}".', error: false);
      widget.onChanged();
      _load();
    }
  }

  Future<void> _unlink(Map<String, dynamic> d) async {
    if (await guarded(context, () => Api.instance.patch('/api/expenses/documents/${d['id']}/', {'expense': null}))) {
      if (!mounted) return;
      snack(context, 'Document unlinked.', error: false);
      widget.onChanged();
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return Scaffold(
      backgroundColor: Colors.transparent,
      floatingActionButton: FloatingActionButton.extended(
        onPressed: uploading ? null : _upload,
        icon: uploading
            ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
            : const Icon(Icons.upload_file_rounded),
        label: Text(uploading ? 'Uploading...' : 'Upload'),
      ),
      body: Constrained(
        maxWidth: 960,
        child: RefreshIndicator(
          onRefresh: () => _load(),
          child: ListView(
            padding: const EdgeInsets.fromLTRB(14, 12, 14, 96),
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
                  hintText: 'Search file name, expense, vendor or invoice no',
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
                    ('all', 'All'), ('image', 'Images'), ('pdf', 'PDF'), ('sheet', 'Spreadsheets'), ('unlinked', 'Unlinked'),
                  ])
                    Padding(
                      padding: const EdgeInsets.only(right: 8),
                      child: ChoiceChip(
                        label: Text(o.$2),
                        selected: kind == o.$1,
                        onSelected: (_) {
                          kind = o.$1;
                          page = 1;
                          _load();
                        },
                      ),
                    ),
                ]),
              ),
              const SizedBox(height: 6),
              if (selected.isNotEmpty)
                Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
                  decoration: BoxDecoration(color: const Color(0xFFEAF1FF), borderRadius: BorderRadius.circular(10)),
                  child: Row(children: [
                    Text('${selected.length} selected', style: const TextStyle(fontWeight: FontWeight.w700, color: kBrand)),
                    const Spacer(),
                    TextButton.icon(
                      onPressed: () => openSignedLink(context, '/api/expenses/documents/zip/',
                          params: {'document_ids': selected.join(',')}),
                      icon: const Icon(Icons.folder_zip_outlined, size: 18),
                      label: const Text('Download ZIP'),
                    ),
                    IconButton(
                        tooltip: 'Clear selection',
                        onPressed: () => setState(selected.clear),
                        icon: const Icon(Icons.close_rounded, size: 18)),
                  ]),
                ),
              if (loading && !firstLoad) const LinearProgressIndicator(minHeight: 2),
              if (firstLoad)
                const LoadingView()
              else if (error != null)
                ErrorView(error!, onRetry: () => _load())
              else if (docs.isEmpty)
                EmptyView(
                  icon: Icons.folder_open_outlined,
                  title: kind == 'all' && _search.text.isEmpty ? 'No documents yet' : 'No matching documents',
                  hint: kind == 'all' && _search.text.isEmpty
                      ? 'Upload invoices and receipts (JPG, PNG, PDF, XLS, XLSX, CSV up to 10 MB).'
                      : 'Try another filter or search.',
                  action: kind == 'all' && _search.text.isEmpty
                      ? FilledButton.icon(onPressed: _upload, icon: const Icon(Icons.upload_file_rounded), label: const Text('Upload documents'))
                      : null,
                )
              else ...[
                Panel(
                  padding: EdgeInsets.zero,
                  child: Column(children: [
                    for (var i = 0; i < docs.length; i++) ...[
                      if (i > 0) const Divider(height: 1, indent: 58),
                      _row(docs[i]),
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

  Widget _row(Map<String, dynamic> d) {
    final id = d['id'] as int;
    final ct = '${d['content_type']}';
    final sel = selected.contains(id);
    final linked = d['expense'] != null
        ? '${d['expense_title']}${'${d['invoice_number'] ?? ''}'.isNotEmpty ? '  (${d['invoice_number']})' : ''}'
        : d['claim'] != null
            ? 'Staff claim: ${d['claim_title']}'
            : null;
    return InkWell(
      onTap: () => selected.isNotEmpty
          ? setState(() => sel ? selected.remove(id) : selected.add(id))
          : showDocumentPreview(context, d),
      onLongPress: () => setState(() => sel ? selected.remove(id) : selected.add(id)),
      child: Container(
        color: sel ? const Color(0xFFEAF1FF) : null,
        padding: const EdgeInsets.fromLTRB(12, 8, 4, 8),
        child: Row(children: [
          sel
              ? const SizedBox(width: 36, height: 36, child: Icon(Icons.check_circle_rounded, color: kAccent))
              : Container(
                  width: 36,
                  height: 36,
                  decoration: BoxDecoration(color: docColor(ct).withValues(alpha: 0.12), borderRadius: BorderRadius.circular(9)),
                  child: Icon(docIcon(ct), size: 19, color: docColor(ct)),
                ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${d['original_name']}', maxLines: 1, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14, color: kInk)),
              const SizedBox(height: 1),
              Text('${d['doc_type_label']}  •  ${fmtBytes(numOf(d['size']))}  •  ${fmtDate('${d['uploaded_at']}'.substring(0, 10))}'
                  '${d['uploaded_by_name'] != null ? '  •  ${d['uploaded_by_name']}' : ''}',
                  maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 11.5, color: kMuted)),
              const SizedBox(height: 3),
              linked == null
                  ? const Pill('Unlinked', kWarn, icon: Icons.link_off_rounded)
                  : Row(children: [
                      const Icon(Icons.link_rounded, size: 13, color: kAccent),
                      const SizedBox(width: 4),
                      Expanded(child: Text(linked, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 11.5, color: kAccent))),
                    ]),
            ]),
          ),
          PopupMenuButton<String>(
            onSelected: (v) {
              switch (v) {
                case 'preview':
                  showDocumentPreview(context, d);
                case 'download':
                  openSignedLink(context, '/api/expenses/documents/$id/file/', params: {'download': '1'});
                case 'replace':
                  _replace(d);
                case 'link':
                  _link(d);
                case 'unlink':
                  _unlink(d);
                case 'delete':
                  _delete(d);
              }
            },
            itemBuilder: (_) => [
              const PopupMenuItem(value: 'preview', child: Text('Preview')),
              const PopupMenuItem(value: 'download', child: Text('Download')),
              const PopupMenuItem(value: 'replace', child: Text('Replace file')),
              if (d['claim'] == null)
                PopupMenuItem(value: d['expense'] == null ? 'link' : 'unlink', child: Text(d['expense'] == null ? 'Link to expense' : 'Unlink from expense')),
              const PopupMenuItem(value: 'delete', child: Text('Delete', style: TextStyle(color: kBad))),
            ],
          ),
        ]),
      ),
    );
  }
}

/// Search-and-pick dialog for linking a document to an expense.
class _ExpensePicker extends StatefulWidget {
  const _ExpensePicker();
  @override
  State<_ExpensePicker> createState() => _ExpensePickerState();
}

class _ExpensePickerState extends State<_ExpensePicker> {
  final _q = TextEditingController();
  Timer? _debounce;
  List<Map<String, dynamic>> items = [];
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _q.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final r = asMap(await Api.instance.get('/api/expenses/', query: {
        if (_q.text.trim().isNotEmpty) 'q': _q.text.trim(),
        'page': '1',
        'page_size': '10',
      }));
      if (mounted) setState(() {
            items = asMapList(r['results']);
            loading = false;
          });
    } on ApiException catch (e) {
      if (mounted) setState(() {
            error = e.message;
            loading = false;
          });
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Link to expense'),
        content: SizedBox(
          width: 420,
          height: 380,
          child: Column(children: [
            TextField(
              controller: _q,
              autofocus: true,
              onChanged: (_) {
                _debounce?.cancel();
                _debounce = Timer(const Duration(milliseconds: 350), _load);
              },
              decoration: fieldDeco('Search expenses', suffix: const Icon(Icons.search_rounded, size: 18)),
            ),
            const SizedBox(height: 8),
            Expanded(
              child: loading
                  ? const LoadingView()
                  : error != null
                      ? ErrorView(error!, onRetry: _load)
                      : items.isEmpty
                          ? const EmptyView(icon: Icons.search_off_rounded, title: 'No expenses found')
                          : ListView(children: [
                              for (final e in items)
                                ListTile(
                                  dense: true,
                                  title: Text('${e['title']}', maxLines: 1, overflow: TextOverflow.ellipsis),
                                  subtitle: Text('${fmtDate('${e['date']}')}  •  ${'${e['vendor_name'] ?? ''}'.isEmpty ? catOf('${e['category']}').label : e['vendor_name']}'),
                                  trailing: Text(fmtMoney(numOf(e['amount'])), style: const TextStyle(fontWeight: FontWeight.w700)),
                                  onTap: () => Navigator.pop(context, e),
                                ),
                            ]),
            ),
          ]),
        ),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel'))],
      );
}
