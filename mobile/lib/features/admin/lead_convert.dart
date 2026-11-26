import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../core/session.dart';
import '../../shared/ui.dart';
import 'client_detail.dart';
import 'lead_common.dart';
import 'project_detail.dart';

const _ink = Color(0xFF172B4D);
const _muted = Color(0xFF718096);
const _green = Color(0xFF169B72);

String? _req(String? v, String label) =>
    (v == null || v.trim().isEmpty) ? '$label is required' : null;

String? _emailRule(String? v) {
  if (v == null || v.trim().isEmpty) return null;
  return RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(v.trim())
      ? null
      : 'Enter a valid email';
}

String? _phoneRule(String? v) {
  if (v == null || v.trim().isEmpty) return null;
  final d = v.replaceAll(RegExp(r'\D'), '');
  return d.length >= 7 && d.length <= 15 ? null : 'Enter a valid phone number';
}

String? _moneyRule(String? v) {
  if (v == null || v.trim().isEmpty) return null;
  final n = double.tryParse(v.trim());
  return (n == null || n < 0) ? 'Enter a valid amount' : null;
}

/// Confirmation screen for "Convert Lead to Client" (+ optional project).
/// Pops with `true` once the lead was converted.
class LeadConvertScreen extends StatefulWidget {
  final Map<String, dynamic> lead;
  final Session session;
  final List<Map<String, dynamic>> employees;

  const LeadConvertScreen({
    super.key,
    required this.lead,
    required this.session,
    required this.employees,
  });

  @override
  State<LeadConvertScreen> createState() => _LeadConvertScreenState();
}

class _LeadConvertScreenState extends State<LeadConvertScreen> {
  final _form = GlobalKey<FormState>();
  final _scroll = ScrollController();

  // client
  late final TextEditingController _company;
  late final TextEditingController _contact;
  late final TextEditingController _email;
  late final TextEditingController _phone;
  late final TextEditingController _whatsapp;
  late final TextEditingController _website;
  late final TextEditingController _address;
  late final TextEditingController _industry;
  late final TextEditingController _serviceType;
  late String _clientType;

  // options
  bool _createProject = true;
  bool _transferNotes = true;

  // project
  late final TextEditingController _pName;
  late final TextEditingController _pDesc;
  late final TextEditingController _pType;
  late final TextEditingController _pCategory;
  late final TextEditingController _pBudget;
  String? _startDate;
  String? _deadline;
  String _priority = 'MEDIUM';
  dynamic _manager;
  final Set<dynamic> _team = {};

  bool _busy = false;
  String? _error;

  Map<String, dynamic> get l => widget.lead;

  @override
  void initState() {
    super.initState();
    String s(String k) => (l[k] ?? '').toString();
    final company = s('company_name').trim().isEmpty ? s('name') : s('company_name');
    _company = TextEditingController(text: company);
    _contact = TextEditingController(text: s('name'));
    _email = TextEditingController(text: s('email'));
    _phone = TextEditingController(text: s('phone'));
    _whatsapp = TextEditingController(text: s('whatsapp'));
    _website = TextEditingController(text: s('website'));
    _address = TextEditingController(text: s('address'));
    _industry = TextEditingController(text: s('industry'));
    _serviceType = TextEditingController(text: s('interested_service'));
    _clientType = s('client_type').isEmpty ? 'COMPANY' : s('client_type');

    final service = s('interested_service').trim();
    _pName = TextEditingController(
        text: service.isEmpty ? '$company Project' : '$company - $service');
    _pDesc = TextEditingController(text: s('requirements'));
    _pType = TextEditingController();
    _pCategory = TextEditingController(text: service);
    _pBudget = TextEditingController(
        text: l['estimated_budget'] == null
            ? ''
            : (double.tryParse('${l['estimated_budget']}')?.toStringAsFixed(0) ?? ''));
    _startDate = todayStr();
  }

  @override
  void dispose() {
    for (final c in [
      _company, _contact, _email, _phone, _whatsapp, _website, _address,
      _industry, _serviceType, _pName, _pDesc, _pType, _pCategory, _pBudget
    ]) {
      c.dispose();
    }
    _scroll.dispose();
    super.dispose();
  }

  // ------------------------------------------------------------- submit

  Map<String, dynamic> _payload({int? existingId, bool allowDuplicate = false}) {
    String t(TextEditingController c) => c.text.trim();
    final body = <String, dynamic>{
      'options': {
        'create_project': _createProject,
        'transfer_notes': _transferNotes,
      },
      'allow_duplicate': allowDuplicate,
    };
    if (existingId != null) {
      body['existing_client_id'] = existingId;
    } else {
      body['client'] = {
        'company_name': t(_company),
        'contact_person': t(_contact),
        'client_type': _clientType,
        'email': t(_email),
        'phone': t(_phone),
        'whatsapp': t(_whatsapp),
        'website': t(_website),
        'address': t(_address),
        'industry': t(_industry),
        'service_type': t(_serviceType),
      };
    }
    if (_createProject) {
      body['project'] = {
        'name': t(_pName),
        'description': t(_pDesc),
        'project_type': t(_pType),
        'service_category': t(_pCategory),
        'start_date': _startDate,
        'deadline': _deadline,
        'budget': t(_pBudget).isEmpty ? null : t(_pBudget),
        'priority': _priority,
        'project_manager': _manager,
        'team_members': _team.toList(),
      };
    }
    return body;
  }

  void _showError(String message) {
    setState(() => _error = message);
    if (_scroll.hasClients) {
      _scroll.animateTo(0,
          duration: const Duration(milliseconds: 250), curve: Curves.easeOut);
    }
  }

  Future<void> _submit() async {
    if (_busy) return;
    if (!_form.currentState!.validate()) {
      _showError('Please fix the highlighted fields.');
      return;
    }
    if (_createProject &&
        _startDate != null &&
        _deadline != null &&
        _deadline!.compareTo(_startDate!) < 0) {
      _showError('Project deadline cannot be before the start date.');
      return;
    }
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Confirm conversion'),
        content: Text(
          'Convert "${text(l['name'])}" into client "${_company.text.trim()}"'
          '${_createProject ? ' and create project "${_pName.text.trim()}"' : ''}?\n\n'
          'The lead will be marked Converted and cannot be converted again.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Back')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Confirm')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    await _send(_payload());
  }

  Future<void> _send(Map<String, dynamic> body) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final res = asMap(
          await Api.instance.post('/api/leads/${l['id']}/convert/', body));
      if (!mounted) return;
      Navigator.pushReplacement(
        context,
        MaterialPageRoute<bool>(
          builder: (_) => ConversionSuccessScreen(
              result: res, session: widget.session, employees: widget.employees),
        ),
        result: true,
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      final data = e.data;
      if (e.status == 409 && data is Map && data['code'] == 'duplicate_found') {
        setState(() => _busy = false);
        await _handleDuplicates(asMapList(data['duplicates']));
        return;
      }
      setState(() => _busy = false);
      _showError(e.message);
    }
  }

  Future<void> _handleDuplicates(List<Map<String, dynamic>> dups) async {
    final choice = await showDialog<(String, int?)>(
      context: context,
      barrierDismissible: false,
      builder: (ctx) {
        int? selected = dups.isNotEmpty ? dups.first['id'] as int : null;
        return StatefulBuilder(
          builder: (ctx, setD) => AlertDialog(
            icon: const Icon(Icons.warning_amber_rounded, color: Color(0xFFB7791F)),
            title: const Text('Possible duplicate client'),
            content: SizedBox(
              width: 420,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                        'A client with the same phone, email or company name already exists. '
                        'Link this lead to it, or create a separate client.',
                        style: TextStyle(fontSize: 13)),
                    const SizedBox(height: 8),
                    RadioGroup<int?>(
                      groupValue: selected,
                      onChanged: (v) => setD(() => selected = v),
                      child: Column(children: [
                        for (final d in dups)
                          RadioListTile<int?>(
                            contentPadding: EdgeInsets.zero,
                            dense: true,
                            value: d['id'] as int,
                            title: Text(text(d['company_name'])),
                            subtitle: Text([
                              if (text(d['phone'], '').isNotEmpty) d['phone'],
                              if (text(d['email'], '').isNotEmpty) d['email'],
                              'Matched: ${(d['matched_on'] as List).map((x) => pretty('$x')).join(', ')}',
                            ].join('\n')),
                          ),
                      ]),
                    ),
                  ],
                ),
              ),
            ),
            actionsOverflowButtonSpacing: 4,
            actionsOverflowAlignment: OverflowBarAlignment.end,
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(ctx, ('cancel', null)),
                child: const Text('Cancel conversion'),
              ),
              if (widget.session.isSuperAdmin)
                OutlinedButton(
                  onPressed: () => Navigator.pop(ctx, ('new', null)),
                  child: const Text('Create new client'),
                ),
              FilledButton(
                onPressed: selected == null
                    ? null
                    : () => Navigator.pop(ctx, ('link', selected)),
                child: const Text('Link to existing'),
              ),
            ],
          ),
        );
      },
    );
    if (!mounted || choice == null) return;
    switch (choice.$1) {
      case 'link':
        await _send(_payload(existingId: choice.$2));
      case 'new':
        await _send(_payload(allowDuplicate: true));
      default:
        break; // cancelled: stay on the form
    }
  }

  // ----------------------------------------------------------------- UI

  InputDecoration _dec(String label, {String? hint}) => InputDecoration(
        labelText: label,
        hintText: hint,
        isDense: true,
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
        contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 13),
      );

  Widget _tf(
    TextEditingController c,
    String label, {
    TextInputType? type,
    String? Function(String?)? validator,
    int maxLines = 1,
    String? hint,
  }) =>
      TextFormField(
        controller: c,
        keyboardType: type,
        maxLines: maxLines,
        enabled: !_busy,
        validator: validator,
        decoration: _dec(label, hint: hint),
      );

  /// Two columns on wide screens, stacked on phones.
  Widget _pair(Widget a, Widget b) => LayoutBuilder(
        builder: (_, c) => c.maxWidth >= 520
            ? Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(child: a),
                const SizedBox(width: 12),
                Expanded(child: b),
              ])
            : Column(children: [a, const SizedBox(height: 12), b]),
      );

  Widget _gap() => const SizedBox(height: 12);

  Future<void> _pickDate(bool start) async {
    final now = DateTime.now();
    final current = DateTime.tryParse((start ? _startDate : _deadline) ?? '') ?? now;
    final picked = await showDatePicker(
      context: context,
      initialDate: current,
      firstDate: DateTime(now.year - 2),
      lastDate: DateTime(now.year + 5),
    );
    if (picked == null) return;
    final v = picked.toIso8601String().substring(0, 10);
    setState(() => start ? _startDate = v : _deadline = v);
  }

  Widget _dateField(String label, String? value, bool start) => InkWell(
        onTap: _busy ? null : () => _pickDate(start),
        child: InputDecorator(
          decoration: _dec(label).copyWith(
            suffixIcon: value == null
                ? const Icon(Icons.calendar_today, size: 18)
                : IconButton(
                    icon: const Icon(Icons.clear, size: 18),
                    onPressed: _busy
                        ? null
                        : () => setState(() => start ? _startDate = null : _deadline = null),
                  ),
          ),
          child: Text(value == null ? 'Select date' : fmtDate(value),
              style: TextStyle(color: value == null ? _muted : _ink)),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final managers = employeeOpts(widget.employees, managersOnly: true);
    final people = employeeOpts(widget.employees);
    return PopScope(
      canPop: !_busy,
      child: Scaffold(
        backgroundColor: const Color(0xFFF6F8FC),
        appBar: gradientAppBar(
          color: const Color(0xFF244A83),
          title: const Text('Convert to Client'),
        ),
        body: Form(
          key: _form,
          child: ListView(
            controller: _scroll,
            padding: const EdgeInsets.all(16),
            children: [
              Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 760),
                  child: Column(children: [
                    if (_error != null)
                      Container(
                        width: double.infinity,
                        margin: const EdgeInsets.only(bottom: 12),
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: Colors.red.shade50,
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Icon(Icons.error_outline, color: Colors.red.shade700, size: 18),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(_error!,
                                style: TextStyle(color: Colors.red.shade900)),
                          ),
                        ]),
                      ),
                    _leadInfo(),
                    _clientCard(),
                    _optionsCard(),
                    if (_createProject) _projectCard(managers, people),
                    const SizedBox(height: 4),
                    SizedBox(
                      width: double.infinity,
                      height: 48,
                      child: FilledButton.icon(
                        onPressed: _busy ? null : _submit,
                        icon: _busy
                            ? const SizedBox(
                                width: 18,
                                height: 18,
                                child: CircularProgressIndicator(
                                    strokeWidth: 2, color: Colors.white))
                            : const Icon(Icons.check_circle_outline),
                        label: Text(_busy ? 'Converting...' : 'Confirm Conversion'),
                      ),
                    ),
                    TextButton(
                      onPressed: _busy ? null : () => Navigator.pop(context, false),
                      child: const Text('Cancel'),
                    ),
                    const SizedBox(height: 24),
                  ]),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _leadInfo() => SectionCard(
        title: 'Lead information',
        subtitle: 'Read-only. This is what the client details are filled from.',
        trailing: LeadStatusChip((l['status'] ?? '').toString()),
        children: [
          InfoRow('Lead name', text(l['name'])),
          InfoRow('Company', text(l['company_name'])),
          InfoRow('Phone', text(l['phone'])),
          InfoRow('Email', text(l['email'])),
          InfoRow('Lead source', text(l['source_label'])),
          InfoRow('Interested service', text(l['interested_service'])),
          InfoRow('Assigned to', text(l['assigned_to_name'])),
          InfoRow('Estimated budget', money(l['estimated_budget'])),
          InfoRow('Requirements', text(l['requirements'])),
          InfoRow('Notes', text(l['notes'])),
        ],
      );

  Widget _clientCard() => SectionCard(
        title: 'Client information',
        subtitle: 'Review and edit before converting',
        children: [
          SizedBox(
            width: double.infinity,
            child: SegmentedButton<String>(
              segments: const [
                ButtonSegment(
                    value: 'COMPANY', label: Text('Company'), icon: Icon(Icons.apartment)),
                ButtonSegment(
                    value: 'INDIVIDUAL', label: Text('Individual'), icon: Icon(Icons.person)),
              ],
              selected: {_clientType},
              onSelectionChanged:
                  _busy ? null : (s) => setState(() => _clientType = s.first),
            ),
          ),
          _gap(),
          _pair(
            _tf(_company, 'Client / Company name *',
                validator: (v) => _req(v, 'Company name')),
            _tf(_contact, 'Contact person'),
          ),
          _gap(),
          _pair(
            _tf(_email, 'Email',
                type: TextInputType.emailAddress, validator: _emailRule),
            _tf(_phone, 'Phone', type: TextInputType.phone, validator: _phoneRule),
          ),
          _gap(),
          _pair(
            _tf(_whatsapp, 'WhatsApp number',
                type: TextInputType.phone, validator: _phoneRule),
            _tf(_website, 'Website', type: TextInputType.url, hint: 'https://'),
          ),
          _gap(),
          _pair(_tf(_industry, 'Industry'), _tf(_serviceType, 'Service type')),
          _gap(),
          _tf(_address, 'Address', maxLines: 2),
        ],
      );

  Widget _optionsCard() => SectionCard(
        title: 'Conversion options',
        children: [
          const CheckboxListTile(
            value: true,
            onChanged: null,
            dense: true,
            contentPadding: EdgeInsets.zero,
            controlAffinity: ListTileControlAffinity.leading,
            title: Text('Convert lead into client'),
            subtitle: Text('Required'),
          ),
          CheckboxListTile(
            value: _createProject,
            onChanged: _busy ? null : (v) => setState(() => _createProject = v ?? false),
            dense: true,
            contentPadding: EdgeInsets.zero,
            controlAffinity: ListTileControlAffinity.leading,
            title: const Text('Create project automatically'),
            subtitle: const Text('Optional. Team and manager can be set later.'),
          ),
          CheckboxListTile(
            value: _transferNotes,
            onChanged: _busy ? null : (v) => setState(() => _transferNotes = v ?? false),
            dense: true,
            contentPadding: EdgeInsets.zero,
            controlAffinity: ListTileControlAffinity.leading,
            title: const Text('Transfer lead requirements and notes'),
            subtitle: const Text('Added to the client notes and project description'),
          ),
          const CheckboxListTile(
            value: true,
            onChanged: null,
            dense: true,
            contentPadding: EdgeInsets.zero,
            controlAffinity: ListTileControlAffinity.leading,
            title: Text('Preserve lead activity history'),
            subtitle: Text('Always kept on the lead and linked to the client'),
          ),
        ],
      );

  Widget _projectCard(List<Opt> managers, List<Opt> people) => SectionCard(
        title: 'Project',
        subtitle: 'The new project is linked to this client automatically',
        children: [
          _tf(_pName, 'Project name *',
              validator: (v) => _createProject ? _req(v, 'Project name') : null),
          _gap(),
          _tf(_pDesc, 'Project description', maxLines: 3),
          _gap(),
          _pair(_tf(_pType, 'Project type', hint: 'Website, App, Branding...'),
              _tf(_pCategory, 'Service category')),
          _gap(),
          _pair(_dateField('Start date', _startDate, true),
              _dateField('Expected deadline', _deadline, false)),
          _gap(),
          _pair(
            _tf(_pBudget, 'Budget / project amount (\u20B9)',
                type: const TextInputType.numberWithOptions(decimal: true),
                validator: _moneyRule),
            DropdownButtonFormField<String>(
              initialValue: _priority,
              isExpanded: true,
              decoration: _dec('Priority'),
              items: [
                for (final o in priorityOpts)
                  DropdownMenuItem(value: o.value as String, child: Text(o.label)),
              ],
              onChanged: _busy ? null : (v) => setState(() => _priority = v ?? 'MEDIUM'),
            ),
          ),
          _gap(),
          DropdownButtonFormField<dynamic>(
            initialValue: managers.any((o) => o.value == _manager) ? _manager : null,
            isExpanded: true,
            decoration: _dec('Project manager (optional)'),
            items: [
              const DropdownMenuItem<dynamic>(value: null, child: Text('-- None --')),
              for (final o in managers)
                DropdownMenuItem<dynamic>(
                    value: o.value, child: Text(o.label, overflow: TextOverflow.ellipsis)),
            ],
            onChanged: _busy ? null : (v) => setState(() => _manager = v),
          ),
          if (people.isNotEmpty) ...[
            _gap(),
            const Text('Team members (optional)',
                style: TextStyle(fontSize: 12, color: _muted)),
            const SizedBox(height: 6),
            Wrap(spacing: 6, runSpacing: 4, children: [
              for (final o in people)
                FilterChip(
                  label: Text(o.label),
                  selected: _team.contains(o.value),
                  onSelected: _busy
                      ? null
                      : (on) => setState(() => on ? _team.add(o.value) : _team.remove(o.value)),
                ),
            ]),
          ],
        ],
      );
}

// ----------------------------------------------------------- success screen

class ConversionSuccessScreen extends StatelessWidget {
  final Map<String, dynamic> result;
  final Session session;
  final List<Map<String, dynamic>> employees;

  const ConversionSuccessScreen({
    super.key,
    required this.result,
    required this.session,
    required this.employees,
  });

  Map<String, dynamic> get _client => asMap(result['client']);
  Map<String, dynamic> get _project => asMap(result['project']);
  bool get _hasProject => result['project'] != null;

  Future<void> _viewClient(BuildContext context) => Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => ClientDetailScreen(clientId: _client['id'] as int),
        ),
      );

  Future<void> _viewProject(BuildContext context) async {
    List<Map<String, dynamic>> clients = [];
    try {
      clients = asMapList(await Api.instance.get('/api/clients/'));
    } on ApiException {
      // The detail screen still opens; it only needs this for editing.
    }
    if (!context.mounted) return;
    await Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => ProjectDetailScreen(
          projectId: _project['id'] as int,
          clients: clients,
          employees: employees,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final created = _client['created'] == true;
    final title = _hasProject
        ? 'Client and Project created successfully!'
        : created
            ? 'Lead successfully converted into Client!'
            : 'Lead linked to the existing client!';
    return Scaffold(
      backgroundColor: const Color(0xFFF6F8FC),
      appBar: gradientAppBar(
        color: const Color(0xFF244A83),
        title: const Text('Conversion complete'),
      ),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: Column(children: [
              const SizedBox(height: 12),
              Container(
                width: 76,
                height: 76,
                decoration: BoxDecoration(
                  color: _green.withValues(alpha: 0.12),
                  shape: BoxShape.circle,
                ),
                child: const Icon(Icons.check_rounded, color: _green, size: 44),
              ),
              const SizedBox(height: 14),
              Text(title,
                  textAlign: TextAlign.center,
                  style: const TextStyle(
                      fontSize: 20, fontWeight: FontWeight.w800, color: _ink)),
              const SizedBox(height: 18),
              SectionCard(title: 'Summary', children: [
                InfoRow('Client name', text(_client['name'])),
                InfoRow('Client ID', '${_client['id']}'),
                if (_hasProject) InfoRow('Project name', text(_project['name'])),
                if (_hasProject) InfoRow('Project ID', '${_project['id']}'),
                InfoRow('Conversion date', fmtDateTime(result['converted_at'])),
                InfoRow('Converted by', text(result['converted_by'])),
              ]),
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  onPressed: () => _viewClient(context),
                  icon: const Icon(Icons.business),
                  label: const Text('View Client'),
                ),
              ),
              if (_hasProject) ...[
                const SizedBox(height: 10),
                SizedBox(
                  width: double.infinity,
                  child: OutlinedButton.icon(
                    onPressed: () => _viewProject(context),
                    icon: const Icon(Icons.folder_open_outlined),
                    label: const Text('View Project'),
                  ),
                ),
              ],
              const SizedBox(height: 6),
              TextButton(
                onPressed: () => Navigator.popUntil(context, (r) => r.isFirst),
                child: const Text('Back to Leads'),
              ),
            ]),
          ),
        ),
      ]),
    );
  }
}
