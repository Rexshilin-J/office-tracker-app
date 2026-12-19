import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/api.dart';
import '../../shared/ui.dart';
import 'lead_common.dart' show SectionCard, fmtDateTime, text;

const Color _muted = Color(0xFF718096);

/// Super Admin: connect WhatsApp (Meta Cloud API) and Meta Lead Ads.
/// Secrets are write-only: the server never sends them back, only a hint.
class IntegrationsScreen extends StatefulWidget {
  const IntegrationsScreen({super.key});

  @override
  State<IntegrationsScreen> createState() => _IntegrationsScreenState();
}

class _IntegrationsScreenState extends State<IntegrationsScreen> {
  Map<String, dynamic>? s;
  String? error;
  String? busy; // 'whatsapp' | 'meta_leads' while a connection test runs

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = asMap(await Api.instance.get('/api/integrations/settings/'));
      if (mounted) {
        setState(() {
          s = d;
          error = null;
        });
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  Future<void> _copy(String label, String value) async {
    await Clipboard.setData(ClipboardData(text: value));
    if (mounted) snack(context, '$label copied.', error: false);
  }

  Future<void> _editWhatsApp() async {
    final saved = await showSubmitForm(
      context,
      title: 'WhatsApp connection',
      fields: [
        FDef('phone_number_id', 'Phone Number ID',
            initial: s?['phone_number_id']),
        const FDef('access_token', 'Access Token (blank = keep old)',
            type: FType.password),
        const FDef('app_secret', 'App Secret (blank = keep old)',
            type: FType.password),
      ],
      submit: (v) => Api.instance.patch('/api/integrations/settings/', {
        'phone_number_id': (v['phone_number_id'] ?? '').toString().trim(),
        'access_token': (v['access_token'] ?? '').toString().trim(),
        'app_secret': (v['app_secret'] ?? '').toString().trim(),
      }),
    );
    if (saved) _load();
  }

  Future<void> _editPage() async {
    final saved = await showSubmitForm(
      context,
      title: 'Meta Lead Ads connection',
      fields: const [
        FDef('page_token', 'Page Access Token (blank = keep old)',
            type: FType.password),
        FDef('app_secret', 'App Secret (blank = keep old)',
            type: FType.password),
      ],
      submit: (v) => Api.instance.patch('/api/integrations/settings/', {
        'page_token': (v['page_token'] ?? '').toString().trim(),
        'app_secret': (v['app_secret'] ?? '').toString().trim(),
      }),
    );
    if (saved) _load();
  }

  Future<void> _editCapi() async {
    final saved = await showSubmitForm(
      context,
      title: 'Conversions API (CRM)',
      fields: [
        FDef('capi_dataset_id', 'Dataset ID (Pixel ID)',
            initial: s?['capi_dataset_id']),
        const FDef('capi_token', 'Access Token (blank = keep old)',
            type: FType.password),
        FDef('capi_enabled', 'Send lead stages to Meta',
            type: FType.select,
            required: true,
            options: const [
              Opt(true, 'Yes - on'),
              Opt(false, 'No - off'),
            ],
            initial: s?['capi_enabled'] == true),
        FDef('capi_test_event_code', 'Test event code (testing time mattum)',
            initial: s?['capi_test_event_code']),
        FDef('capi_crm_name', 'CRM name Meta-la theriyum',
            initial: s?['capi_crm_name']),
      ],
      submit: (v) => Api.instance.patch('/api/integrations/settings/', {
        'capi_dataset_id': (v['capi_dataset_id'] ?? '').toString().trim(),
        'capi_token': (v['capi_token'] ?? '').toString().trim(),
        'capi_enabled': v['capi_enabled'] == true,
        'capi_test_event_code':
            (v['capi_test_event_code'] ?? '').toString().trim(),
        'capi_crm_name': (v['capi_crm_name'] ?? '').toString().trim(),
      }),
    );
    if (saved) _load();
  }

  Future<void> _sendPending() async {
    setState(() => busy = 'capi_send');
    try {
      final r = asMap(await Api.instance.post(
          '/api/integrations/capi/send/', {'retry_failed': true}));
      if (!mounted) return;
      snack(
          context,
          'Sent ${r['sent'] ?? 0}, failed ${r['failed'] ?? 0}, '
          'skipped ${r['skipped'] ?? 0}',
          error: false);
      _load();
    } on ApiException catch (e) {
      if (mounted) snack(context, e.message);
    } finally {
      if (mounted) setState(() => busy = null);
    }
  }

  Future<void> _test(String target) async {
    setState(() => busy = target);
    try {
      final r = asMap(await Api.instance
          .post('/api/integrations/settings/test/', {'target': target}));
      if (!mounted) return;
      final who = [text(r['name'], ''), text(r['number'], '')]
          .where((x) => x.isNotEmpty)
          .join('  ');
      snack(context, 'Connected${who.isEmpty ? '' : ': $who'}', error: false);
    } on ApiException catch (e) {
      if (mounted) snack(context, e.message);
    } finally {
      if (mounted) setState(() => busy = null);
    }
  }

  Future<void> _newVerifyToken() async {
    if (!await confirm(context, 'New verify token',
        'Meta-la webhook-la pazhaya token irundha adhai maathanum. Continue?')) {
      return;
    }
    if (!mounted) return;
    if (await guarded(
        context,
        () => Api.instance.patch(
            '/api/integrations/settings/', {'regenerate_verify_token': true}))) {
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = s;
    return Scaffold(
      appBar: AppBar(title: const Text('WhatsApp & Meta')),
      body: d == null
          ? (error != null
              ? Padding(
                  padding: const EdgeInsets.all(16), child: ErrorBanner(error!))
              : const Center(child: CircularProgressIndicator()))
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 760),
                      child: Column(children: [
                        if (error != null) ErrorBanner(error!),
                        _help(),
                        _whatsApp(d),
                        _metaLeads(d),
                        _capi(d),
                        _verify(d),
                      ]),
                    ),
                  ),
                ],
              ),
            ),
    );
  }

  Widget _help() => const SectionCard(
        title: 'How to connect',
        subtitle: 'developers.facebook.com -> My Apps',
        children: [
          Text(
            '1. Meta app create pannunga (Business type), WhatsApp product add pannunga.\n'
            '2. WhatsApp -> API Setup-la Phone Number ID and ippo irukkura Access Token edunga '
            '(permanent token venum-na System User token).\n'
            '3. App settings -> Basic-la App Secret edunga.\n'
            '4. Keezha irukkura values-a inga save pannunga, Test connection click pannunga.\n'
            '5. Meta-la Webhooks-la Callback URL + Verify token paste pannunga. '
            'WhatsApp: "messages" field subscribe. Lead Ads: Page -> "leadgen" subscribe.',
            style: TextStyle(fontSize: 13, color: _muted, height: 1.45),
          ),
        ],
      );

  Widget _status(bool ok, String yes, String no) => Chip(
        label: Text(ok ? yes : no, style: const TextStyle(fontSize: 12)),
        avatar: Icon(ok ? Icons.check_circle : Icons.error_outline,
            size: 16, color: ok ? Colors.green : Colors.orange),
        visualDensity: VisualDensity.compact,
      );

  Widget _kv(String k, String v) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(children: [
          SizedBox(
              width: 130,
              child: Text(k,
                  style: const TextStyle(color: _muted, fontSize: 13))),
          Expanded(
              child: Text(v.isEmpty ? 'Not set' : v,
                  style: const TextStyle(fontWeight: FontWeight.w600))),
        ]),
      );

  Widget _event(Map<String, dynamic>? ev) {
    if (ev == null) {
      return const Text('Innum edhuvum vara-la.',
          style: TextStyle(color: _muted, fontSize: 12));
    }
    final ok = ev['ok'] == true;
    return Text(
      'Last: ${fmtDateTime(ev['at'])}  \u2022  ${text(ev['summary'], '')}',
      style: TextStyle(fontSize: 12, color: ok ? Colors.green.shade700 : Colors.red),
    );
  }

  Widget _urlRow(String label, String value) => ListTile(
        contentPadding: EdgeInsets.zero,
        dense: true,
        title: Text(label, style: const TextStyle(fontSize: 12, color: _muted)),
        subtitle: SelectableText(value,
            style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
        trailing: IconButton(
          tooltip: 'Copy',
          icon: const Icon(Icons.copy, size: 18),
          onPressed: () => _copy(label, value),
        ),
      );

  Widget _whatsApp(Map<String, dynamic> d) => SectionCard(
        title: 'WhatsApp',
        subtitle: 'Customer message -> automatic Lead + chat',
        trailing: _status(d['whatsapp_ready'] == true, 'Ready', 'Not set'),
        children: [
          _kv('Phone Number ID', text(d['phone_number_id'], '')),
          _kv('Access Token', text(d['access_token_hint'], '')),
          _kv('App Secret', text(d['app_secret_hint'], '')),
          const SizedBox(height: 6),
          _urlRow('Callback URL', text(d['whatsapp_webhook_url'], '')),
          _event(d['last_whatsapp_event'] == null
              ? null
              : asMap(d['last_whatsapp_event'])),
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 6, children: [
            FilledButton.icon(
              onPressed: _editWhatsApp,
              icon: const Icon(Icons.edit, size: 18),
              label: const Text('Edit'),
            ),
            OutlinedButton.icon(
              onPressed: busy != null ? null : () => _test('whatsapp'),
              icon: busy == 'whatsapp'
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.wifi_tethering, size: 18),
              label: const Text('Test connection'),
            ),
          ]),
        ],
      );

  Widget _metaLeads(Map<String, dynamic> d) => SectionCard(
        title: 'Meta Lead Ads',
        subtitle: 'Facebook / Instagram form fill -> Lead',
        trailing: _status(d['meta_leads_ready'] == true, 'Ready', 'Not set'),
        children: [
          _kv('Page Token', text(d['page_token_hint'], '')),
          _kv('App Secret', text(d['app_secret_hint'], '')),
          const SizedBox(height: 6),
          _urlRow('Callback URL', text(d['meta_leads_webhook_url'], '')),
          _event(d['last_meta_leads_event'] == null
              ? null
              : asMap(d['last_meta_leads_event'])),
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 6, children: [
            FilledButton.icon(
              onPressed: _editPage,
              icon: const Icon(Icons.edit, size: 18),
              label: const Text('Edit'),
            ),
            OutlinedButton.icon(
              onPressed: busy != null ? null : () => _test('meta_leads'),
              icon: busy == 'meta_leads'
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.wifi_tethering, size: 18),
              label: const Text('Test connection'),
            ),
          ]),
        ],
      );

  Widget _capi(Map<String, dynamic> d) {
    final st = asMap(d['capi_stats']);
    final err = text(st['last_error'], '');
    return SectionCard(
      title: 'Conversions API (CRM -> Meta)',
      subtitle: 'Lead status maarumbodhu Meta-ku theriyum (Lead Ads leads mattum)',
      trailing: _status(d['capi_ready'] == true, 'On', 'Off'),
      children: [
        _kv('Dataset ID', text(d['capi_dataset_id'], '')),
        _kv('Access Token', text(d['capi_token_hint'], '')),
        _kv('Test code', text(d['capi_test_event_code'], '')),
        const SizedBox(height: 4),
        Text(
          'Sent ${st['sent'] ?? 0}   \u2022   Waiting ${st['pending'] ?? 0}   '
          '\u2022   Failed ${st['failed'] ?? 0}   \u2022   Skipped ${st['skipped'] ?? 0}',
          style: const TextStyle(fontSize: 12, color: _muted),
        ),
        if (err.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: Text('Last error: $err',
                style: const TextStyle(fontSize: 12, color: Colors.red)),
          ),
        const Padding(
          padding: EdgeInsets.only(top: 6),
          child: Text(
            'Meta Lead Ads-la vandha leads status maaruna, adhu (Contacted, Won, Lost...) '
            'Meta-ku pogum. Testing-ku Events Manager -> Test events code kudunga.',
            style: TextStyle(fontSize: 12, color: _muted, height: 1.4),
          ),
        ),
        const SizedBox(height: 10),
        Wrap(spacing: 8, runSpacing: 6, children: [
          FilledButton.icon(
            onPressed: _editCapi,
            icon: const Icon(Icons.edit, size: 18),
            label: const Text('Edit'),
          ),
          OutlinedButton.icon(
            onPressed: busy != null ? null : () => _test('capi'),
            icon: busy == 'capi'
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.wifi_tethering, size: 18),
            label: const Text('Test connection'),
          ),
          OutlinedButton.icon(
            onPressed: busy != null || d['capi_ready'] != true
                ? null
                : _sendPending,
            icon: const Icon(Icons.send, size: 18),
            label: const Text('Send waiting / retry'),
          ),
        ]),
      ],
    );
  }

  Widget _verify(Map<String, dynamic> d) => SectionCard(
        title: 'Verify token',
        subtitle: 'Rendu webhook-kum ithe token thaan Meta-la podanum',
        children: [
          _urlRow('Verify token', text(d['verify_token'], '')),
          TextButton.icon(
            onPressed: _newVerifyToken,
            icon: const Icon(Icons.refresh, size: 18),
            label: const Text('Generate new token'),
          ),
        ],
      );
}
