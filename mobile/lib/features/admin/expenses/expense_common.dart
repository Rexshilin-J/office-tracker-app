import 'package:flutter/material.dart';
import 'package:file_picker/file_picker.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../core/api.dart';
import '../../../shared/ui.dart';

// ------------------------------------------------------------------ palette
const Color kInk = Color(0xFF172B4D);
const Color kMuted = Color(0xFF718096);
const Color kBorder = Color(0xFFE6EBF2);
const Color kBrand = Color(0xFF244A83);
const Color kAccent = Color(0xFF356AE6);
const Color kOk = Color(0xFF169B72);
const Color kWarn = Color(0xFFD97706);
const Color kBad = Color(0xFFDC5B5B);
const Color kPage = Color(0xFFF6F8FC);

// ---------------------------------------------------------------- categories
// NOTE: employee_expenses_tab.dart imports ExpCat, catOf, expenseCats,
// fmtMoney and paymentOpts - keep these names and signatures stable.

class ExpCat {
  final String key;
  final String label;
  final IconData icon;
  final Color color;
  const ExpCat(this.key, this.label, this.icon, this.color);
}

const List<ExpCat> expenseCats = [
  ExpCat('SALARY', 'Salary', Icons.payments_rounded, Color(0xFF2E7D32)),
  ExpCat('RENT', 'Rent', Icons.home_work_rounded, Color(0xFF5E35B1)),
  ExpCat('UTILITIES', 'Utilities', Icons.bolt_rounded, Color(0xFFF9A825)),
  ExpCat('TRAVEL', 'Travel', Icons.flight_rounded, Color(0xFF0288D1)),
  ExpCat('FOOD', 'Food', Icons.restaurant_rounded, Color(0xFFEF6C00)),
  ExpCat('SUPPLIES', 'Supplies', Icons.inventory_2_rounded, Color(0xFF00897B)),
  ExpCat('SOFTWARE', 'Software', Icons.computer_rounded, Color(0xFF3949AB)),
  ExpCat('MARKETING', 'Marketing', Icons.campaign_rounded, Color(0xFFD81B60)),
  ExpCat('MAINTENANCE', 'Maintenance', Icons.build_rounded, Color(0xFF6D4C41)),
  ExpCat('OTHER', 'Other', Icons.category_rounded, Color(0xFF607D8B)),
];

const List<Color> _customPalette = [
  Color(0xFF0097A7), Color(0xFF7B1FA2), Color(0xFF558B2F), Color(0xFFC62828),
  Color(0xFF455A64), Color(0xFFAD1457),
];

/// Admin-managed categories (Expense Settings). The built-in list above is the
/// fallback while loading and for the employee claim form.
class ExpenseMeta {
  ExpenseMeta._();
  static final ExpenseMeta instance = ExpenseMeta._();

  List<Map<String, dynamic>> all = [];
  bool loaded = false;

  List<Map<String, dynamic>> get active =>
      all.where((c) => c['is_active'] != false).toList();

  Future<void> load({bool force = false}) async {
    if (loaded && !force) return;
    all = asMapList(await Api.instance.get('/api/expenses/categories/', query: {'all': '1'}));
    loaded = true;
  }

  String? labelOf(String key) {
    for (final c in all) {
      if (c['key'] == key) return c['label']?.toString();
    }
    return null;
  }
}

ExpCat catOf(String key) {
  for (final c in expenseCats) {
    if (c.key == key) {
      final custom = ExpenseMeta.instance.labelOf(key);
      return custom == null || custom == c.label ? c : ExpCat(c.key, custom, c.icon, c.color);
    }
  }
  final label = ExpenseMeta.instance.labelOf(key);
  if (label == null) return expenseCats.last;
  return ExpCat(key, label, Icons.sell_rounded,
      _customPalette[key.codeUnits.fold<int>(0, (a, b) => a + b) % _customPalette.length]);
}

const List<Opt> paymentOpts = [
  Opt('CASH', 'Cash'),
  Opt('UPI', 'UPI'),
  Opt('CARD', 'Card'),
  Opt('BANK', 'Bank Transfer'),
  Opt('CHEQUE', 'Cheque'),
];

// ----------------------------------------------------------------- formatting
double numOf(dynamic v) => double.tryParse('${v ?? 0}') ?? 0;

/// 1234567.5 -> ₹12,34,567.50  (Indian digit grouping)
String fmtMoney(num value) {
  final neg = value < 0;
  final abs = value.abs();
  final hasFraction = (abs * 100).round() % 100 != 0;
  final parts = abs.toStringAsFixed(hasFraction ? 2 : 0).split('.');
  final digits = parts[0];
  String grouped = digits;
  if (digits.length > 3) {
    var rest = digits.substring(0, digits.length - 3);
    final last3 = digits.substring(digits.length - 3);
    final chunks = <String>[];
    while (rest.length > 2) {
      chunks.insert(0, rest.substring(rest.length - 2));
      rest = rest.substring(0, rest.length - 2);
    }
    if (rest.isNotEmpty) chunks.insert(0, rest);
    grouped = '${chunks.join(',')},$last3';
  }
  return '${neg ? '-' : ''}₹$grouped${parts.length > 1 ? '.${parts[1]}' : ''}';
}

String fmtCompact(num v) {
  if (v >= 10000000) return '${(v / 10000000).toStringAsFixed(1)}Cr';
  if (v >= 100000) return '${(v / 100000).toStringAsFixed(1)}L';
  if (v >= 1000) return '${(v / 1000).toStringAsFixed(1)}K';
  return v.round().toString();
}

const List<String> kMonths = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'
];

String fmtDate(String iso) {
  final d = DateTime.tryParse(iso);
  if (d == null) return iso;
  return '${d.day} ${kMonths[d.month - 1]} ${d.year}';
}

String fmtDateTimeShort(dynamic iso) {
  final d = DateTime.tryParse('${iso ?? ''}')?.toLocal();
  if (d == null) return '';
  final h = d.hour % 12 == 0 ? 12 : d.hour % 12;
  final m = d.minute.toString().padLeft(2, '0');
  return '${d.day} ${kMonths[d.month - 1]} ${d.year}, $h:$m ${d.hour >= 12 ? 'PM' : 'AM'}';
}

String fmtBytes(num b) {
  if (b >= 1024 * 1024) return '${(b / 1024 / 1024).toStringAsFixed(1)} MB';
  if (b >= 1024) return '${(b / 1024).toStringAsFixed(0)} KB';
  return '${b.round()} B';
}

String isoDate(DateTime d) => d.toIso8601String().substring(0, 10);

// ------------------------------------------------------------------- widgets

/// Centres content and caps its width so wide screens stay readable.
class Constrained extends StatelessWidget {
  final Widget child;
  final double maxWidth;
  const Constrained({super.key, required this.child, this.maxWidth = 1180});
  @override
  Widget build(BuildContext context) => Align(
        alignment: Alignment.topCenter,
        heightFactor: 1,
        child: ConstrainedBox(constraints: BoxConstraints(maxWidth: maxWidth), child: child),
      );
}

/// White bordered container with an optional title row. The one card style used
/// across the module (no gradients, no shadows).
class Panel extends StatelessWidget {
  final String? title;
  final Widget? trailing;
  final Widget child;
  final EdgeInsets padding;
  const Panel({super.key, this.title, this.trailing, required this.child, this.padding = const EdgeInsets.all(14)});

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        padding: padding,
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: kBorder),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (title != null) ...[
              Row(children: [
                Expanded(
                  child: Text(title!,
                      style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14, color: kInk)),
                ),
                if (trailing != null) trailing!,
              ]),
              const SizedBox(height: 12),
            ],
            child,
          ],
        ),
      );
}

/// Compact KPI tile: label, one number, optional hint line. Tappable.
class Kpi extends StatelessWidget {
  final String label;
  final String value;
  final String? hint;
  final Color color;
  final IconData icon;
  final VoidCallback? onTap;
  const Kpi({
    super.key,
    required this.label,
    required this.value,
    this.hint,
    this.color = kAccent,
    required this.icon,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) => Material(
        color: Colors.white,
        borderRadius: BorderRadius.circular(12),
        child: InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: onTap,
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: kBorder),
            ),
            child: Row(children: [
              Container(
                width: 34,
                height: 34,
                decoration: BoxDecoration(
                  color: color.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(9),
                ),
                child: Icon(icon, size: 18, color: color),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(label, maxLines: 1, overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 11.5, color: kMuted)),
                  FittedBox(
                    fit: BoxFit.scaleDown,
                    alignment: Alignment.centerLeft,
                    child: Text(value,
                        style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: color)),
                  ),
                  if (hint != null)
                    Text(hint!, maxLines: 1, overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontSize: 10.5, color: kMuted)),
                ]),
              ),
            ]),
          ),
        ),
      );
}

/// Lays children out in equal columns that adapt to the width.
class AdaptiveGrid extends StatelessWidget {
  final List<Widget> children;
  final double minTileWidth;
  final double gap;
  const AdaptiveGrid({super.key, required this.children, this.minTileWidth = 170, this.gap = 10});

  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, c) {
        final cols = (c.maxWidth / minTileWidth).floor().clamp(1, children.length < 1 ? 1 : children.length);
        final w = (c.maxWidth - gap * (cols - 1)) / cols;
        return Wrap(
          spacing: gap,
          runSpacing: gap,
          children: [for (final ch in children) SizedBox(width: w, child: ch)],
        );
      });
}

class LoadingView extends StatelessWidget {
  const LoadingView({super.key});
  @override
  Widget build(BuildContext context) =>
      const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator()));
}

class ErrorView extends StatelessWidget {
  final String message;
  final VoidCallback? onRetry;
  const ErrorView(this.message, {super.key, this.onRetry});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.all(28),
        child: Center(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Icon(Icons.error_outline_rounded, color: kBad, size: 34),
            const SizedBox(height: 10),
            Text(message, textAlign: TextAlign.center, style: const TextStyle(color: kInk)),
            if (onRetry != null) ...[
              const SizedBox(height: 12),
              OutlinedButton.icon(
                  onPressed: onRetry, icon: const Icon(Icons.refresh_rounded), label: const Text('Try again')),
            ],
          ]),
        ),
      );
}

class EmptyView extends StatelessWidget {
  final IconData icon;
  final String title;
  final String? hint;
  final Widget? action;
  const EmptyView({super.key, required this.icon, required this.title, this.hint, this.action});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.all(32),
        child: Center(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Icon(icon, size: 38, color: const Color(0xFFB7C2D3)),
            const SizedBox(height: 10),
            Text(title, style: const TextStyle(fontWeight: FontWeight.w700, color: kInk)),
            if (hint != null) ...[
              const SizedBox(height: 4),
              Text(hint!, textAlign: TextAlign.center, style: const TextStyle(color: kMuted, fontSize: 13)),
            ],
            if (action != null) ...[const SizedBox(height: 14), action!],
          ]),
        ),
      );
}

class Pill extends StatelessWidget {
  final String text;
  final Color color;
  final IconData? icon;
  const Pill(this.text, this.color, {super.key, this.icon});
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(20),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          if (icon != null) ...[Icon(icon, size: 11, color: color), const SizedBox(width: 3)],
          Text(text, style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w700, color: color)),
        ]),
      );
}

/// "Page 2 of 5  ‹ ›" footer for paginated lists.
class PageBar extends StatelessWidget {
  final int page;
  final int totalPages;
  final int count;
  final ValueChanged<int> onPage;
  const PageBar({super.key, required this.page, required this.totalPages, required this.count, required this.onPage});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          IconButton(
              tooltip: 'Previous page',
              onPressed: page > 1 ? () => onPage(page - 1) : null,
              icon: const Icon(Icons.chevron_left_rounded)),
          Text('Page $page of $totalPages  •  $count total',
              style: const TextStyle(fontSize: 12.5, color: kMuted)),
          IconButton(
              tooltip: 'Next page',
              onPressed: page < totalPages ? () => onPage(page + 1) : null,
              icon: const Icon(Icons.chevron_right_rounded)),
        ]),
      );
}

InputDecoration fieldDeco(String label, {String? hint, String? prefix, Widget? suffix}) => InputDecoration(
      labelText: label,
      hintText: hint,
      prefixText: prefix,
      suffixIcon: suffix,
      isDense: true,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
    );

// ----------------------------------------------------------- links / documents

/// Asks the server for a short-lived signed link and opens it in the browser /
/// system viewer. Works the same on Android, iOS and web, and never puts the
/// login token in a URL.
Future<bool> openSignedLink(BuildContext context, String path, {Map<String, String> params = const {}}) async {
  try {
    final r = asMap(await Api.instance.post('/api/expenses/link/', {'path': path, 'params': params}));
    final ok = await launchUrl(Uri.parse('${r['url']}'), mode: LaunchMode.externalApplication);
    if (!ok && context.mounted) snack(context, 'Could not open the file on this device.');
    return ok;
  } on ApiException catch (e) {
    if (context.mounted) snack(context, e.message);
    return false;
  }
}

const List<String> kDocExts = ['jpg', 'jpeg', 'png', 'pdf', 'xls', 'xlsx', 'csv'];
const int kMaxDocBytes = 10 * 1024 * 1024;

Future<List<UploadFile>> pickDocuments(BuildContext context, {bool multiple = true}) async {
  final r = await FilePicker.platform.pickFiles(
    allowMultiple: multiple,
    type: FileType.custom,
    allowedExtensions: kDocExts,
    withData: true,
  );
  if (r == null) return [];
  final out = <UploadFile>[];
  for (final f in r.files) {
    final b = f.bytes;
    if (b == null) continue;
    if (b.length > kMaxDocBytes) {
      if (context.mounted) snack(context, '${f.name} is larger than 10 MB and was skipped.');
      continue;
    }
    out.add(UploadFile(f.name, b));
  }
  return out;
}

/// Uploads files; if the server says a file already exists, asks before keeping
/// the duplicate. Returns the created document maps, or null on failure/cancel.
Future<List<Map<String, dynamic>>?> uploadDocs(
  BuildContext context,
  List<UploadFile> files, {
  String path = '/api/expenses/documents/',
  Map<String, String> fields = const {},
}) async {
  Future<dynamic> send(bool allowDup) => Api.instance.upload(
        path,
        fields: {...fields, if (allowDup) 'allow_duplicate': 'true'},
        files: files,
      );
  try {
    dynamic r;
    try {
      r = await send(false);
    } on ApiException catch (e) {
      final code = asMap(e.data)['code'];
      if (e.status == 409 && code == 'duplicate_file') {
        if (!context.mounted) return null;
        final keep = await confirm(context, 'Duplicate file',
            'An identical file was already uploaded. Upload it again anyway?');
        if (!keep) return null;
        r = await send(true);
      } else {
        rethrow;
      }
    }
    return asMapList(asMap(r)['documents']);
  } on ApiException catch (e) {
    if (context.mounted) snack(context, e.message);
    return null;
  }
}

IconData docIcon(String contentType) {
  if (contentType.startsWith('image/')) return Icons.image_outlined;
  if (contentType == 'application/pdf') return Icons.picture_as_pdf_outlined;
  return Icons.table_chart_outlined;
}

Color docColor(String contentType) {
  if (contentType.startsWith('image/')) return const Color(0xFF0288D1);
  if (contentType == 'application/pdf') return kBad;
  return kOk;
}

/// Preview dialog. Images render inline (fetched with the login token);
/// PDFs and spreadsheets open in the system viewer through a signed link.
Future<void> showDocumentPreview(BuildContext context, Map<String, dynamic> doc) {
  return showDialog<void>(
    context: context,
    builder: (_) => _DocumentPreview(doc: doc),
  );
}

class _DocumentPreview extends StatefulWidget {
  final Map<String, dynamic> doc;
  const _DocumentPreview({required this.doc});
  @override
  State<_DocumentPreview> createState() => _DocumentPreviewState();
}

class _DocumentPreviewState extends State<_DocumentPreview> {
  late final Future<dynamic>? _bytes;
  String get _path => '/api/expenses/documents/${widget.doc['id']}/file/';
  bool get _isImage => '${widget.doc['content_type']}'.startsWith('image/');

  @override
  void initState() {
    super.initState();
    _bytes = _isImage ? Api.instance.getBytes(_path) : null;
  }

  @override
  Widget build(BuildContext context) {
    final d = widget.doc;
    final ct = '${d['content_type']}';
    return Dialog(
      insetPadding: const EdgeInsets.all(16),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 720, maxHeight: 640),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 8, 4),
            child: Row(children: [
              Icon(docIcon(ct), color: docColor(ct)),
              const SizedBox(width: 10),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('${d['original_name']}', maxLines: 1, overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w700)),
                  Text('${fmtBytes(numOf(d['size']))}  •  ${fmtDateTimeShort(d['uploaded_at'])}',
                      style: const TextStyle(fontSize: 12, color: kMuted)),
                ]),
              ),
              IconButton(
                  tooltip: 'Close', onPressed: () => Navigator.pop(context), icon: const Icon(Icons.close_rounded)),
            ]),
          ),
          const Divider(height: 1),
          Flexible(
            child: _isImage
                ? FutureBuilder<dynamic>(
                    future: _bytes,
                    builder: (context, s) {
                      if (s.connectionState != ConnectionState.done) return const LoadingView();
                      if (s.hasError) return ErrorView('${s.error}');
                      return InteractiveViewer(
                        maxScale: 5,
                        child: Image.memory(s.data, fit: BoxFit.contain,
                            errorBuilder: (_, __, ___) => const ErrorView('This image could not be displayed.')),
                      );
                    },
                  )
                : EmptyView(
                    icon: docIcon(ct),
                    title: ct == 'application/pdf' ? 'PDF document' : 'Spreadsheet',
                    hint: 'Open it in your device\'s viewer.',
                    action: FilledButton.icon(
                      onPressed: () => openSignedLink(context, _path),
                      icon: const Icon(Icons.open_in_new_rounded),
                      label: const Text('Open'),
                    ),
                  ),
          ),
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.all(8),
            child: Row(mainAxisAlignment: MainAxisAlignment.end, children: [
              TextButton.icon(
                onPressed: () => openSignedLink(context, _path, params: {'download': '1'}),
                icon: const Icon(Icons.download_rounded),
                label: const Text('Download'),
              ),
            ]),
          ),
        ]),
      ),
    );
  }
}

/// Small tappable attachment chip: icon + name + size.
class DocChip extends StatelessWidget {
  final Map<String, dynamic> doc;
  final VoidCallback? onTap;
  final VoidCallback? onDelete;
  const DocChip({super.key, required this.doc, this.onTap, this.onDelete});

  @override
  Widget build(BuildContext context) {
    final ct = '${doc['content_type']}';
    return InputChip(
      avatar: Icon(docIcon(ct), size: 16, color: docColor(ct)),
      label: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 150),
        child: Text('${doc['original_name']}', overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12)),
      ),
      onPressed: onTap,
      onDeleted: onDelete,
      visualDensity: VisualDensity.compact,
    );
  }
}
