import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../shared/ui.dart';
import 'lead_common.dart' show SectionCard, fmtDateTime;

const Color _muted = Color(0xFF718096);

/// The WhatsApp chat of one lead, with a reply box (Meta allows free text only
/// within 24 hours of the customer's last message).
class LeadWhatsAppCard extends StatefulWidget {
  final int leadId;
  const LeadWhatsAppCard({super.key, required this.leadId});

  @override
  State<LeadWhatsAppCard> createState() => _LeadWhatsAppCardState();
}

class _LeadWhatsAppCardState extends State<LeadWhatsAppCard> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  Timer? _timer;
  List<Map<String, dynamic>> messages = [];
  bool configured = false;
  bool canReply = false;
  bool hasNumber = true;
  bool loaded = false;
  bool sending = false;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(const Duration(seconds: 10), (_) => _load());
  }

  @override
  void dispose() {
    _timer?.cancel();
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final d = asMap(await Api.instance
          .get('/api/integrations/whatsapp/messages/?lead=${widget.leadId}'));
      if (!mounted) return;
      final list = asMapList(d['messages']);
      final grew = list.length != messages.length;
      setState(() {
        messages = list;
        configured = d['configured'] == true;
        canReply = d['can_reply'] == true;
        hasNumber = d['has_number'] != false;
        loaded = true;
        error = null;
      });
      if (grew) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (_scroll.hasClients) {
            _scroll.jumpTo(_scroll.position.maxScrollExtent);
          }
        });
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  Future<void> _send() async {
    final body = _input.text.trim();
    if (body.isEmpty || sending) return;
    setState(() => sending = true);
    try {
      await Api.instance.post('/api/integrations/whatsapp/send/',
          {'lead': widget.leadId, 'text': body});
      _input.clear();
      await _load();
    } on ApiException catch (e) {
      if (mounted) snack(context, e.message);
    } finally {
      if (mounted) setState(() => sending = false);
    }
  }

  String _tick(String status) {
    switch (status) {
      case 'READ':
        return '\u2713\u2713 read';
      case 'DELIVERED':
        return '\u2713\u2713';
      case 'FAILED':
        return 'failed';
      default:
        return '\u2713';
    }
  }

  Widget _bubble(Map<String, dynamic> m) {
    final out = m['direction'] == 'OUT';
    return Align(
      alignment: out ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: const BoxConstraints(maxWidth: 420),
        margin: const EdgeInsets.symmetric(vertical: 3),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: out ? const Color(0xFFDCF8C6) : const Color(0xFFF1F5F9),
          borderRadius: BorderRadius.circular(12),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            Align(
              alignment: Alignment.centerLeft,
              child: Text((m['text'] ?? '').toString(),
                  style: const TextStyle(fontSize: 14)),
            ),
            const SizedBox(height: 3),
            Text(
              '${fmtDateTime(m['created_at'])}${out ? '   ${_tick((m['status'] ?? '').toString())}' : ''}',
              style: const TextStyle(fontSize: 10, color: _muted),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!loaded && error == null) return const SizedBox.shrink();
    return SectionCard(
      title: 'WhatsApp',
      subtitle: !configured
          ? 'Not connected'
          : messages.isEmpty
              ? 'No messages yet'
              : '${messages.length} messages',
      children: [
        if (error != null) ErrorBanner(error!),
        if (!configured)
          const Text(
            'WhatsApp connect aagala. Leads -> "WhatsApp & Meta"-la connect pannunga.',
            style: TextStyle(fontSize: 13, color: _muted),
          )
        else ...[
          if (messages.isNotEmpty)
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 340),
              child: ListView(
                controller: _scroll,
                shrinkWrap: true,
                children: [for (final m in messages) _bubble(m)],
              ),
            ),
          if (!hasNumber)
            const Text('Indha lead-ku WhatsApp / phone number illa.',
                style: TextStyle(fontSize: 12, color: _muted))
          else if (canReply)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Row(children: [
                Expanded(
                  child: TextField(
                    controller: _input,
                    minLines: 1,
                    maxLines: 4,
                    maxLength: 4096,
                    decoration: const InputDecoration(
                      hintText: 'Type a reply',
                      counterText: '',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                IconButton.filled(
                  onPressed: sending ? null : _send,
                  icon: sending
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.send),
                ),
              ]),
            )
          else
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text(
                'Customer last 24 hours-la reply pannala. Meta rule: antha neram '
                'approved template message thaan anuppa mudiyum, free text mudiyaadhu.',
                style: TextStyle(fontSize: 12, color: _muted),
              ),
            ),
        ],
      ],
    );
  }
}
