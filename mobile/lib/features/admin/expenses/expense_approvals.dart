import 'dart:async';

import 'package:flutter/material.dart';

import '../../../core/api.dart';
import '../../../shared/ui.dart';
import 'expense_common.dart';

/// Admin approval workflow for staff reimbursement claims.
class ExpenseApprovals extends StatefulWidget {
  final ValueNotifier<int> refreshSignal;
  final VoidCallback onChanged;
  const ExpenseApprovals({super.key, required this.refreshSignal, required this.onChanged});

  @override
  State<ExpenseApprovals> createState() => _ExpenseApprovalsState();
}

class _ExpenseApprovalsState extends State<ExpenseApprovals> with AutomaticKeepAliveClientMixin {
  final _search = TextEditingController();
  Timer? _debounce;
  List<Map<String, dynamic>> claims = [];
  String status = 'PENDING';
  bool loading = true;
  String? error;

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

  Future<void> _load() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final r = await Api.instance.get('/api/expenses/admin/claims/', query: {
        if (status != 'ALL') 'status': status,
        if (_search.text.trim().isNotEmpty) 'q': _search.text.trim(),
      });
      if (mounted) setState(() {
            claims = asMapList(r);
            loading = false;
          });
    } on ApiException catch (e) {
      if (mounted) setState(() {
            error = e.message;
            loading = false;
          });
    }
  }

  /// Confirmation dialog with a comment box. Rejecting requires a reason.
  Future<void> _decide(Map<String, dynamic> c, String decision) async {
    final approve = decision == 'APPROVED';
    final note = TextEditingController();
    final formKey = GlobalKey<FormState>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(approve ? 'Approve this claim?' : 'Reject this claim?'),
        content: Form(
          key: formKey,
          child: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${c['title']}', style: const TextStyle(fontWeight: FontWeight.w700)),
              Text('${fmtMoney(numOf(c['amount']))}  •  ${c['submitted_by_name'] ?? 'Employee'}',
                  style: const TextStyle(color: kMuted, fontSize: 13)),
              const SizedBox(height: 14),
              TextFormField(
                controller: note,
                maxLines: 3,
                autofocus: !approve,
                decoration: fieldDeco(approve ? 'Comment (optional)' : 'Reason for rejection',
                    hint: approve ? 'e.g. Approved for reimbursement' : 'Tell the employee why'),
                validator: (v) => !approve && (v ?? '').trim().isEmpty ? 'A reason is required to reject' : null,
              ),
              const SizedBox(height: 8),
              const Text('This decision and your comment are recorded in the audit history.',
                  style: TextStyle(fontSize: 12, color: kMuted)),
            ]),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: approve ? kOk : kBad),
            onPressed: () {
              if (formKey.currentState!.validate()) Navigator.pop(ctx, true);
            },
            child: Text(approve ? 'Approve' : 'Reject'),
          ),
        ],
      ),
    );
    final text = note.text.trim();
    note.dispose();
    if (ok != true || !mounted) return;
    final done = await guarded(context, () => Api.instance.post(
        '/api/expenses/admin/claims/${c['id']}/review/', {'status': decision, 'note': text}));
    if (!mounted) return;
    if (done) {
      snack(context, approve ? 'Claim approved.' : 'Claim rejected.', error: false);
      widget.onChanged();
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return Constrained(
      maxWidth: 900,
      child: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(14, 12, 14, 24),
          children: [
            TextField(
              controller: _search,
              onChanged: (_) {
                _debounce?.cancel();
                _debounce = Timer(const Duration(milliseconds: 400), _load);
              },
              decoration: InputDecoration(
                hintText: 'Search claim, notes or employee',
                prefixIcon: const Icon(Icons.search_rounded, size: 20),
                isDense: true,
                filled: true,
                fillColor: Colors.white,
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: const BorderSide(color: kBorder)),
                enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: const BorderSide(color: kBorder)),
              ),
            ),
            const SizedBox(height: 10),
            SizedBox(
              width: double.infinity,
              child: SegmentedButton<String>(
                showSelectedIcon: false,
                style: const ButtonStyle(visualDensity: VisualDensity.compact),
                segments: const [
                  ButtonSegment(value: 'PENDING', label: Text('Pending')),
                  ButtonSegment(value: 'APPROVED', label: Text('Approved')),
                  ButtonSegment(value: 'REJECTED', label: Text('Rejected')),
                  ButtonSegment(value: 'ALL', label: Text('All')),
                ],
                selected: {status},
                onSelectionChanged: (v) {
                  status = v.first;
                  _load();
                },
              ),
            ),
            const SizedBox(height: 12),
            if (loading)
              const LoadingView()
            else if (error != null)
              ErrorView(error!, onRetry: _load)
            else if (claims.isEmpty)
              EmptyView(
                icon: status == 'PENDING' ? Icons.task_alt_rounded : Icons.inbox_outlined,
                title: status == 'PENDING' ? 'No pending approvals' : 'No claims found',
                hint: status == 'PENDING' ? 'New employee claims will appear here.' : 'Try another status or search.',
              )
            else
              for (final c in claims) ...[_card(c), const SizedBox(height: 10)],
          ],
        ),
      ),
    );
  }

  Widget _card(Map<String, dynamic> c) {
    final st = '${c['status']}';
    final color = st == 'APPROVED' ? kOk : st == 'REJECTED' ? kBad : kWarn;
    final docs = asMapList(c['documents']);
    final cat = catOf('${c['category']}');
    return Panel(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Container(
            width: 36,
            height: 36,
            decoration: BoxDecoration(color: cat.color.withValues(alpha: 0.13), borderRadius: BorderRadius.circular(10)),
            child: Icon(cat.icon, size: 18, color: cat.color),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${c['title']}', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14.5, color: kInk)),
              Text(
                  '${c['submitted_by_name'] ?? 'Employee'}  •  ${c['category_label'] ?? cat.label}  •  ${fmtDate('${c['date']}')}'
                  '${c['project_name'] != null ? '  •  ${c['project_name']}' : ''}',
                  style: const TextStyle(fontSize: 12, color: kMuted)),
            ]),
          ),
          Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Text(fmtMoney(numOf(c['amount'])), style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 15)),
            const SizedBox(height: 3),
            Pill('${c['status_label'] ?? st}', color),
          ]),
        ]),
        if ('${c['notes'] ?? ''}'.isNotEmpty) ...[
          const SizedBox(height: 8),
          Text('${c['notes']}', style: const TextStyle(fontSize: 13, color: kInk)),
        ],
        const SizedBox(height: 8),
        if (docs.isEmpty && c['receipt'] == null)
          const Text('No receipt attached', style: TextStyle(fontSize: 12, color: kWarn))
        else
          Wrap(spacing: 6, runSpacing: 4, children: [
            for (final d in docs) DocChip(doc: d, onTap: () => showDocumentPreview(context, d)),
            if (c['receipt'] != null && docs.isEmpty)
              ActionChip(
                avatar: const Icon(Icons.receipt_outlined, size: 16),
                label: const Text('Receipt', style: TextStyle(fontSize: 12)),
                visualDensity: VisualDensity.compact,
                onPressed: () => openSignedLink(context, '/api/expenses/claims/${c['id']}/receipt/'),
              ),
          ]),
        if (st != 'PENDING') ...[
          const Divider(height: 18),
          Text('${st == 'APPROVED' ? 'Approved' : 'Rejected'} by ${c['reviewed_by_name'] ?? 'admin'}'
              '${c['reviewed_at'] != null ? '  •  ${fmtDateTimeShort(c['reviewed_at'])}' : ''}',
              style: const TextStyle(fontSize: 12, color: kMuted)),
          if ('${c['review_note'] ?? ''}'.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 3),
              child: Text('"${c['review_note']}"', style: const TextStyle(fontSize: 13, fontStyle: FontStyle.italic, color: kInk)),
            ),
        ] else ...[
          const SizedBox(height: 10),
          Row(mainAxisAlignment: MainAxisAlignment.end, children: [
            OutlinedButton.icon(
              onPressed: () => _decide(c, 'REJECTED'),
              style: OutlinedButton.styleFrom(foregroundColor: kBad),
              icon: const Icon(Icons.close_rounded, size: 18),
              label: const Text('Reject'),
            ),
            const SizedBox(width: 8),
            FilledButton.icon(
              onPressed: () => _decide(c, 'APPROVED'),
              style: FilledButton.styleFrom(backgroundColor: kOk),
              icon: const Icon(Icons.check_rounded, size: 18),
              label: const Text('Approve'),
            ),
          ]),
        ],
      ]),
    );
  }
}
