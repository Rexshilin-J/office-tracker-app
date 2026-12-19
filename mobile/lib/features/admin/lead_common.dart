import 'package:flutter/material.dart';

import '../../shared/ui.dart';

const _ink = Color(0xFF172B4D);
const _muted = Color(0xFF718096);

/// Statuses an admin can pick by hand. CONVERTED is only set by the
/// "Convert to Client" action on the server.
const List<Opt> leadStatusOpts = [
  Opt('NEW', 'New'),
  Opt('CONTACTED', 'Contacted'),
  Opt('FOLLOW_UP', 'Follow-up'),
  Opt('PROPOSAL_SENT', 'Proposal sent'),
  Opt('WON', 'Won'),
  Opt('LOST', 'Lost'),
];

const List<Opt> leadSourceOpts = [
  Opt('WEBSITE', 'Website'),
  Opt('REFERRAL', 'Referral'),
  Opt('SOCIAL_MEDIA', 'Social media'),
  Opt('COLD_CALL', 'Cold call'),
  Opt('WALK_IN', 'Walk-in'),
  Opt('ADVERTISEMENT', 'Advertisement'),
  Opt('WHATSAPP', 'WhatsApp'),
  Opt('META_ADS', 'Meta Ads'),
  Opt('OTHER', 'Other'),
];

const List<Opt> clientTypeOpts = [
  Opt('COMPANY', 'Company'),
  Opt('INDIVIDUAL', 'Individual'),
];

Color leadStatusColor(String s) {
  switch (s) {
    case 'NEW':
      return const Color(0xFF356AE6);
    case 'CONTACTED':
      return const Color(0xFF0D9488);
    case 'FOLLOW_UP':
      return const Color(0xFFB7791F);
    case 'PROPOSAL_SENT':
      return const Color(0xFF7257C8);
    case 'WON':
      return const Color(0xFF169B72);
    case 'LOST':
      return const Color(0xFFD64545);
    case 'CONVERTED':
      return const Color(0xFF244A83);
    default:
      return Colors.grey;
  }
}

class LeadStatusChip extends StatelessWidget {
  final String status;
  const LeadStatusChip(this.status, {super.key});

  @override
  Widget build(BuildContext context) {
    final c = leadStatusColor(status);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
      decoration: BoxDecoration(
        color: c.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(pretty(status),
          style: TextStyle(color: c, fontSize: 12, fontWeight: FontWeight.w700)),
    );
  }
}

const _months = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'
];

/// "20 Nov 2026, 5:02 PM" (device local time).
String fmtDateTime(dynamic iso) {
  final d = DateTime.tryParse((iso ?? '').toString())?.toLocal();
  if (d == null) return '--';
  return '${d.day} ${_months[d.month - 1]} ${d.year}, ${fmtTime(iso)}';
}

String fmtDate(dynamic iso) {
  final d = DateTime.tryParse((iso ?? '').toString())?.toLocal();
  if (d == null) return '--';
  return '${d.day} ${_months[d.month - 1]} ${d.year}';
}

String money(dynamic v) {
  if (v == null || v.toString().isEmpty) return '--';
  final n = double.tryParse(v.toString());
  if (n == null) return v.toString();
  final s = n.toStringAsFixed(n == n.roundToDouble() ? 0 : 2);
  return '\u20B9$s';
}

String text(dynamic v, [String fallback = '--']) {
  final s = (v ?? '').toString().trim();
  return s.isEmpty ? fallback : s;
}

/// White rounded card with a title, used by lead / client / convert screens.
class SectionCard extends StatelessWidget {
  final String title;
  final String? subtitle;
  final List<Widget> children;
  final Widget? trailing;
  const SectionCard({
    super.key,
    required this.title,
    required this.children,
    this.subtitle,
    this.trailing,
  });

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        margin: const EdgeInsets.only(bottom: 14),
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: const Color(0xFFE8EDF4)),
          boxShadow: const [
            BoxShadow(
                color: Color(0x070B1F44), blurRadius: 12, offset: Offset(0, 3))
          ],
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(
              child: Text(title,
                  style: const TextStyle(
                      fontSize: 16, fontWeight: FontWeight.w800, color: _ink)),
            ),
            if (trailing != null) trailing!,
          ]),
          if (subtitle != null) ...[
            const SizedBox(height: 3),
            Text(subtitle!, style: const TextStyle(fontSize: 12, color: _muted)),
          ],
          const SizedBox(height: 12),
          ...children,
        ]),
      );
}

class InfoRow extends StatelessWidget {
  final String label;
  final String value;
  const InfoRow(this.label, this.value, {super.key});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(
            width: 120,
            child: Text(label,
                style: const TextStyle(fontSize: 12, color: _muted)),
          ),
          Expanded(
            child: Text(value,
                style: const TextStyle(
                    fontSize: 13, fontWeight: FontWeight.w600, color: _ink)),
          ),
        ]),
      );
}
