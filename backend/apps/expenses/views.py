import csv
import io
import re
import zipfile
from datetime import date, timedelta

from django.conf import settings
from django.core.paginator import EmptyPage, Paginator
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import FileResponse, HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import generics
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import can, capability

from . import services
from .models import (
    Expense,
    ExpenseAuditLog,
    ExpenseCategory,
    ExpenseClaim,
    ExpenseDocument,
    ProjectBudget,
    RecurringExpense,
)
from .serializers import (
    AuditLogSerializer,
    DocumentDetailSerializer,
    ExpenseCategorySerializer,
    ExpenseClaimSerializer,
    ExpenseDocumentSerializer,
    ExpenseSerializer,
    ProjectBudgetSerializer,
    RecurringExpenseSerializer,
)

PERMS = [IsAuthenticated, capability("manage_expenses")]
# Views that a browser may open with a short-lived signed `?t=` link.
LINK_AUTH = [TokenAuthentication, services.SignedLinkAuthentication]
TRUTHY = {"1", "true", "yes", "on"}


def _flag(v):
    return str(v or "").strip().lower() in TRUTHY


def _bad(field, msg):
    from rest_framework.exceptions import ValidationError

    return ValidationError({field: msg})


def _date_param(p, key):
    raw = p.get(key)
    if not raw:
        return None
    try:
        d = parse_date(raw) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw) else None
    except ValueError:
        d = None
    if d is None:
        raise _bad(key, "Use YYYY-MM-DD.")
    return d


def _decimal_param(p, key):
    from decimal import Decimal, InvalidOperation

    raw = p.get(key)
    if not raw:
        return None
    try:
        return Decimal(raw)
    except InvalidOperation:
        raise _bad(key, "Must be a number.")


def paginate(request, qs, serializer_cls, context=None, default_size=25, max_size=100, cap=500, extra=None):
    """Opt-in pagination: without ?page= the response is the plain list the app
    has always received (capped), so existing clients keep working."""
    context = context or {"request": request}
    p = request.query_params
    if "page" not in p:
        return Response(serializer_cls(qs[:cap] if cap else qs, many=True, context=context).data)
    try:
        size = max(1, min(int(p.get("page_size", default_size)), max_size))
        page_no = max(1, int(p.get("page", 1)))
    except ValueError:
        raise _bad("page", "page and page_size must be integers.")
    paginator = Paginator(qs, size)
    try:
        page = paginator.page(page_no)
    except EmptyPage:
        page = paginator.page(paginator.num_pages)
    return Response({
        "count": paginator.count, "page": page.number, "page_size": size,
        "total_pages": paginator.num_pages,
        "results": serializer_cls(page.object_list, many=True, context=context).data,
        **(extra or {}),
    })


ORDERINGS = {
    "date": "date", "amount": "amount", "title": "title", "category": "category",
    "created": "created_at", "vendor": "vendor_name", "invoice": "invoice_number",
}


def _ordering(raw, mapping, default):
    out = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        desc = part.startswith("-")
        col = mapping.get(part.lstrip("-"))
        if col is None:
            raise _bad("ordering", f"Sort by one of: {', '.join(sorted(mapping))}.")
        out.append(("-" if desc else "") + col)
    return out + ["-id"] if out else default


def filtered(request, qs=None):
    """Filters: ?category= ?payment_method= ?project= ?from= ?to= ?q= ?min_amount=
    ?max_amount= ?has_document=true|false ?missing_invoice=true ?ids=1,2,3"""
    qs = Expense.objects.select_related("project", "created_by", "recurring_source") if qs is None else qs
    p = request.query_params
    if p.get("category"):
        qs = qs.filter(category=p["category"].upper())
    if p.get("payment_method"):
        qs = qs.filter(payment_method=p["payment_method"].upper())
    if p.get("project"):
        qs = qs.filter(project_id=p["project"]) if p["project"].isdigit() else qs.none()
    if p.get("ids"):
        ids = [int(i) for i in p["ids"].split(",") if i.strip().isdigit()]
        qs = qs.filter(pk__in=ids)
    if (d := _date_param(p, "from")):
        qs = qs.filter(date__gte=d)
    if (d := _date_param(p, "to")):
        qs = qs.filter(date__lte=d)
    if (n := _decimal_param(p, "min_amount")) is not None:
        qs = qs.filter(amount__gte=n)
    if (n := _decimal_param(p, "max_amount")) is not None:
        qs = qs.filter(amount__lte=n)
    if p.get("q"):
        q = p["q"].strip()
        qs = qs.filter(
            Q(title__icontains=q) | Q(notes__icontains=q) | Q(vendor_name__icontains=q)
            | Q(invoice_number__icontains=q) | Q(vendor_gstin__icontains=q)
        )
    if p.get("has_document") not in (None, ""):
        qs = qs.annotate(_dc=Count("documents", distinct=True))
        qs = qs.filter(_dc__gt=0) if _flag(p["has_document"]) else qs.filter(_dc=0)
    if _flag(p.get("missing_invoice")):
        qs = qs.filter(pk__in=services.missing_invoice_qs().values("pk"))
    return qs


class ExpenseListCreateAPIView(generics.ListCreateAPIView):
    """GET  /api/expenses/            plain list; add ?page= for pagination, ?ordering=-date,amount
    POST /api/expenses/            create (409 on a duplicate invoice unless allow_duplicate=true)"""

    serializer_class = ExpenseSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get_queryset(self):
        qs = filtered(self.request).annotate(doc_count=Count("documents", distinct=True))
        return qs.order_by(*_ordering(self.request.query_params.get("ordering"), ORDERINGS, ["-date", "-id"]))

    def list(self, request, *args, **kwargs):
        qs = self.get_queryset()
        extra = None
        if "page" in request.query_params:
            extra = {"total_amount": float(qs.order_by().aggregate(t=Sum("amount"))["t"] or 0)}
        return paginate(request, qs, ExpenseSerializer, extra=extra)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data
        dups = services.find_duplicate_expenses(
            invoice_number=v.get("invoice_number", ""), vendor_gstin=v.get("vendor_gstin", ""),
            vendor_name=v.get("vendor_name", ""), amount=v.get("amount"), on_date=v.get("date") or timezone.localdate(),
            title=v.get("title", ""),
        )
        strong = [d for d in dups if d["strength"] == "STRONG"]
        if strong and not _flag(request.data.get("allow_duplicate")):
            return Response({"detail": "An expense with this vendor and invoice number already exists.",
                             "code": "duplicate_invoice", "duplicates": dups}, status=409)
        expense = serializer.save(created_by=request.user)
        services.audit(request.user, "EXPENSE", expense.id, "CREATE",
                       f'Created "{expense.title}" for {expense.amount}',
                       {"snapshot": services.snapshot(expense), "duplicates": [d["expense_id"] for d in dups]},
                       expense_id=expense.id)
        data = ExpenseSerializer(expense, context={"request": request}).data
        data["duplicates"] = dups
        return Response(data, status=201)


class ExpenseDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ExpenseSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    queryset = Expense.objects.select_related("project", "created_by", "recurring_source")

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        before = services.snapshot(instance)
        serializer = self.get_serializer(instance, data=request.data, partial=kwargs.pop("partial", False))
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data
        inv = v.get("invoice_number", instance.invoice_number)
        gst = v.get("vendor_gstin", instance.vendor_gstin)
        key = lambda i, g, n: (services.norm_invoice_no(i), (g or "").upper(), (n or "").strip().lower())
        changed = key(inv, gst, v.get("vendor_name", instance.vendor_name)) != key(
            instance.invoice_number, instance.vendor_gstin, instance.vendor_name)
        if inv and changed:
            strong = [d for d in services.find_duplicate_expenses(
                invoice_number=inv, vendor_gstin=gst, vendor_name=v.get("vendor_name", instance.vendor_name),
                exclude_id=instance.id) if d["strength"] == "STRONG"]
            if strong and not _flag(request.data.get("allow_duplicate")):
                return Response({"detail": "Another expense already uses this vendor and invoice number.",
                                 "code": "duplicate_invoice", "duplicates": strong}, status=409)
        expense = serializer.save()
        changes = services.diff(before, services.snapshot(expense))
        if changes:
            services.audit(request.user, "EXPENSE", expense.id, "UPDATE",
                           f'Edited "{expense.title}" ({", ".join(sorted(changes))})',
                           {"changes": changes}, expense_id=expense.id)
        return Response(ExpenseSerializer(expense, context={"request": request}).data)

    def perform_destroy(self, instance):
        eid, snap = instance.id, services.snapshot(instance)
        docs = list(instance.documents.values_list("original_name", flat=True))
        services.audit(self.request.user, "EXPENSE", eid, "DELETE", f'Deleted "{instance.title}"',
                       {"snapshot": snap, "documents": docs}, expense_id=eid)
        instance.delete()  # documents cascade; files are removed by the post_delete signal


def _total(qs):
    return float(qs.aggregate(t=Sum("amount"))["t"] or 0)


def _breakdown(qs):
    rows = (
        qs.values("category")
        .annotate(total=Sum("amount"), count=Count("id"))
        .order_by("-total")
    )
    labels = dict(ExpenseCategory.objects.values_list("key", "label"))
    return [
        {"category": r["category"], "label": labels.get(r["category"], r["category"].title()),
         "total": float(r["total"]), "count": r["count"]}
        for r in rows
    ]


def _shift_month(d, delta):
    """First day of the month `delta` months away from d."""
    index = d.year * 12 + (d.month - 1) + delta
    return date(index // 12, index % 12 + 1, 1)


class ExpenseSummaryAPIView(APIView):
    """Numbers for the Expenses screen header and charts."""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        qs = Expense.objects.all()
        today = timezone.localdate()
        this_month = today.replace(day=1)
        last_month = _shift_month(this_month, -1)
        first_of_window = _shift_month(this_month, -5)

        month_qs = qs.filter(date__gte=this_month)
        prev_qs = qs.filter(date__gte=last_month, date__lt=this_month)

        by_month = {
            r["m"]: float(r["total"])
            for r in qs.filter(date__gte=first_of_window)
            .annotate(m=TruncMonth("date"))
            .values("m")
            .annotate(total=Sum("amount"))
        }
        monthly = []
        for i in range(-5, 1):
            first = _shift_month(this_month, i)
            monthly.append(
                {"month": first.strftime("%Y-%m"), "total": by_month.get(first, 0.0)}
            )

        claims = ExpenseClaim.objects.all()
        pending_claims = claims.filter(status="PENDING")
        approved_claims = claims.filter(status="APPROVED")
        rejected_claims = claims.filter(status="REJECTED")

        return Response(
            {
                "total": _total(qs),
                "pending_approval_amount": float(pending_claims.aggregate(t=Sum("amount"))["t"] or 0),
                "approved_claims_amount": float(approved_claims.aggregate(t=Sum("amount"))["t"] or 0),
                "rejected_claims_amount": float(rejected_claims.aggregate(t=Sum("amount"))["t"] or 0),
                "pending_claims_count": pending_claims.count(),
                "approved_claims_count": approved_claims.count(),
                "rejected_claims_count": rejected_claims.count(),
                "count": qs.count(),
                "this_month_total": _total(month_qs),
                "this_month_count": month_qs.count(),
                "last_month_total": _total(prev_qs),
                "by_category": _breakdown(qs),
                "by_category_month": _breakdown(month_qs),
                "monthly": monthly,
                # --- added for the finance dashboard ---
                "by_project": services.budget_rows(qs),
                "missing_invoice_count": services.missing_invoice_qs().count(),
                "budget_alert_count": sum(1 for r in services.budget_rows(qs) if r["status"] in ("WARNING", "OVER")),
                "last_month_count": prev_qs.count(),
                "tax_this_month": float(sum((e.tax_total for e in month_qs.exclude(cgst=None, sgst=None, igst=None)), 0)),
            }
        )


# ------------------------------------------------------- employee expense claims
class MyClaimListCreateAPIView(generics.ListCreateAPIView):
    """
    GET  /api/expenses/claims/?status=PENDING|APPROVED|REJECTED  -> my claims
    POST /api/expenses/claims/                                   -> submit a claim

    Open to every logged-in user but always scoped to their OWN claims.
    New claims are always PENDING; only an approver can change that.
    """

    serializer_class = ExpenseClaimSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    pagination_class = None

    def get_queryset(self):
        qs = ExpenseClaim.objects.filter(submitted_by=self.request.user).select_related(
            "project", "reviewed_by"
        ).prefetch_related("documents")
        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs

    def perform_create(self, serializer):
        serializer.save(submitted_by=self.request.user)


class MyClaimDetailAPIView(generics.RetrieveAPIView):
    """GET /api/expenses/claims/<id>/ - one of my own claims."""

    serializer_class = ExpenseClaimSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return ExpenseClaim.objects.filter(submitted_by=self.request.user).select_related(
            "project", "reviewed_by"
        )

# --------------------------------------------------------- admin claims
from django.db import transaction
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser, JSONParser
from rest_framework.exceptions import ValidationError as DRFValidationError
from .models import ExpenseClaimReview
from .serializers import ExpenseClaimSerializer


class AdminClaimListAPIView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        qs = ExpenseClaim.objects.select_related("submitted_by", "reviewed_by", "project").prefetch_related("documents")
        p = request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"].upper())
        if p.get("category"):
            qs = qs.filter(category=p["category"].upper())
        if p.get("employee"):
            qs = qs.filter(submitted_by_id=p["employee"])
        if p.get("from"):
            qs = qs.filter(date__gte=p["from"])
        if p.get("to"):
            qs = qs.filter(date__lte=p["to"])
        if p.get("q"):
            qs = qs.filter(Q(title__icontains=p["q"]) | Q(notes__icontains=p["q"]) | Q(submitted_by__username__icontains=p["q"]))
        return Response(ExpenseClaimSerializer(qs, many=True, context={"request": request}).data)


class AdminClaimReviewAPIView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def post(self, request, pk):
        decision = str(request.data.get("status", "")).upper()
        note = str(request.data.get("note", "")).strip()
        if decision not in ("APPROVED", "REJECTED"):
            raise DRFValidationError({"status": "Choose APPROVED or REJECTED."})
        if decision == "REJECTED" and not note:
            raise DRFValidationError({"note": "A rejection reason is required."})
        with transaction.atomic():
            claim = ExpenseClaim.objects.select_for_update().get(pk=pk)
            if claim.status != "PENDING":
                raise DRFValidationError({"status": "Only pending claims can be reviewed."})
            claim.review(request.user, decision, note)
            ExpenseClaimReview.objects.create(claim=claim, status=decision, note=note, reviewed_by=request.user)
            services.audit(request.user, "CLAIM", claim.id, f"CLAIM_{decision}",
                           f'{decision.title()} claim "{claim.title}" ({claim.amount}) from {claim.submitted_by.username}',
                           {"note": note, "amount": str(claim.amount)}, claim_id=claim.id)
        return Response(ExpenseClaimSerializer(claim, context={"request": request}).data)


class AdminClaimHistoryAPIView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request, pk):
        if not ExpenseClaim.objects.filter(pk=pk).exists():
            return Response({"detail": "Not found."}, status=404)
        rows = ExpenseClaimReview.objects.filter(claim_id=pk).select_related("reviewed_by")
        return Response([{"status": r.status, "note": r.note, "reviewed_by": r.reviewed_by.username if r.reviewed_by else None, "created_at": r.created_at} for r in rows])


class ExpenseCategoriesAPIView(APIView):
    """GET  /api/expenses/categories/          active categories (add ?all=1 to include inactive)
    POST /api/expenses/categories/          create (Admin Expense Settings)"""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        qs = ExpenseCategory.objects.all()
        if not _flag(request.query_params.get("all")):
            qs = qs.filter(is_active=True)
        counts = dict(Expense.objects.values_list("category").annotate(n=Count("id")))
        return Response(ExpenseCategorySerializer(qs, many=True, context={"counts": counts}).data)

    def post(self, request):
        ser = ExpenseCategorySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if ExpenseCategory.objects.filter(key=ser.validated_data["key"]).exists():
            raise _bad("key", "A category with this key already exists.")
        cat = ser.save()
        services.audit(request.user, "CATEGORY", cat.id, "CREATE", f'Added category "{cat.label}" ({cat.key})')
        return Response(ExpenseCategorySerializer(cat).data, status=201)


class ExpenseCategoryDetailAPIView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS
    PROTECTED = "OTHER"  # fallback bucket - must always exist and stay active

    def _get(self, pk):
        try:
            return ExpenseCategory.objects.get(pk=pk)
        except ExpenseCategory.DoesNotExist:
            raise NotFound("Category not found.")

    def patch(self, request, pk):
        cat = self._get(pk)
        if cat.key == self.PROTECTED and request.data.get("is_active") in (False, "false", "False", 0, "0"):
            raise _bad("is_active", '"Other" is the fallback category and cannot be deactivated.')
        ser = ExpenseCategorySerializer(cat, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        before = {"label": cat.label, "is_active": cat.is_active, "requires_invoice": cat.requires_invoice}
        cat = ser.save()
        after = {"label": cat.label, "is_active": cat.is_active, "requires_invoice": cat.requires_invoice}
        if before != after:
            services.audit(request.user, "CATEGORY", cat.id, "UPDATE", f'Edited category "{cat.label}"',
                           {"changes": services.diff({k: str(v) for k, v in before.items()},
                                                     {k: str(v) for k, v in after.items()})})
        return Response(ExpenseCategorySerializer(cat).data)

    def delete(self, request, pk):
        cat = self._get(pk)
        if cat.key == self.PROTECTED:
            raise _bad("detail", '"Other" is the fallback category and cannot be deleted.')
        used = Expense.objects.filter(category=cat.key).count() + RecurringExpense.objects.filter(category=cat.key).count()
        if used:
            return Response({"detail": f"{used} record(s) use this category. Deactivate it instead of deleting.",
                             "code": "category_in_use"}, status=409)
        services.audit(request.user, "CATEGORY", cat.id, "DELETE", f'Deleted category "{cat.label}"')
        cat.delete()
        return Response(status=204)


# ------------------------------------------------------------------- export
def _safe_cell(v):
    """Neutralise spreadsheet formula injection (=, +, -, @ at the start of a text cell)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


EXPORT_HEADERS = ["Expense ID", "Employee", "Category", "Description", "Amount", "Date", "Payment Method", "Notes",
                  "Project", "Vendor", "Invoice No", "Invoice Date", "GSTIN", "Taxable Amount", "CGST", "SGST", "IGST",
                  "Documents"]


def _export_rows(qs):
    qs = qs.annotate(doc_count=Count("documents", distinct=True))
    labels = dict(ExpenseCategory.objects.values_list("key", "label"))
    rows = []
    for e in qs:
        rows.append([
            e.id, e.created_by.username if e.created_by else "", labels.get(e.category, e.category.title()),
            e.title, str(e.amount), e.date.isoformat(), e.get_payment_method_display(), e.notes,
            e.project.name if e.project else "", e.vendor_name, e.invoice_number,
            e.invoice_date.isoformat() if e.invoice_date else "", e.vendor_gstin,
            "" if e.taxable_amount is None else str(e.taxable_amount), "" if e.cgst is None else str(e.cgst),
            "" if e.sgst is None else str(e.sgst), "" if e.igst is None else str(e.igst), e.doc_count,
        ])
    return [[_safe_cell(c) for c in r] for r in rows]


class ExpenseExportAPIView(APIView):
    """GET /api/expenses/export/?format=csv|xlsx|pdf  (+ the same filters as the list)."""

    authentication_classes = LINK_AUTH
    permission_classes = PERMS

    def perform_content_negotiation(self, request, force=False):
        # DRF would treat ?format=csv as a renderer override and answer 404.
        # Here `format` selects the export type, so bypass URL format negotiation.
        renderer = self.get_renderers()[0]
        return renderer, renderer.media_type

    def get(self, request):
        qs = filtered(request).order_by("-date", "-id")
        fmt = request.query_params.get("format", "csv").lower()
        headers, rows = EXPORT_HEADERS, _export_rows(qs)
        if fmt not in ("csv", "xlsx", "pdf"):
            raise _bad("format", "Use csv, xlsx or pdf.")
        services.audit(request.user, "EXPENSE", None, "EXPORT", f"Exported {len(rows)} expense(s) as {fmt.upper()}",
                       {"format": fmt, "rows": len(rows), "filters": dict(request.query_params.items())})
        if fmt == "csv":
            response = HttpResponse(content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = 'attachment; filename="office-expenses.csv"'
            response.write("\ufeff")
            writer = csv.writer(response)
            writer.writerow(headers)
            writer.writerows(rows)
            return response
        output = io.BytesIO()
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill

            wb = Workbook()
            ws = wb.active
            ws.title = "Expenses"
            ws.append(headers)
            for row in rows:
                ws.append(row)
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="244A83")
                cell.alignment = Alignment(horizontal="center")
            ws.freeze_panes = "A2"
            for col in ws.columns:
                letter = col[0].column_letter
                ws.column_dimensions[letter].width = min(max(max(len(str(c.value or "")) for c in col) + 2, 12), 38)
            wb.save(output)
            response = HttpResponse(output.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            response["Content-Disposition"] = 'attachment; filename="office-expenses.xlsx"'
            return response
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        # PDF keeps the readable columns; the full set is in CSV/XLSX.
        keep = [0, 2, 3, 4, 5, 6, 8, 9, 10, 12]
        pdf_rows = [[headers[i] for i in keep]] + [[str(r[i])[:34] for i in keep] for r in rows]
        total = sum(float(r[4]) for r in rows)
        doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=24, leftMargin=24, topMargin=24, bottomMargin=24)
        table = Table(pdf_rows, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#244A83")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#DCE3ED")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F7FB")]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        styles = getSampleStyleSheet()
        doc.build([Paragraph("OfficeTracker - Expense Report", styles["Title"]),
                   Paragraph(f"{len(rows)} expense(s) - total {total:,.2f}", styles["Normal"]), Spacer(1, 12), table])
        response = HttpResponse(output.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="office-expenses.pdf"'
        return response


# ================================================================ documents
def _doc_access(user, doc, write=False):
    """Admins: everything. Staff: only documents on their OWN claim (write: while pending)."""
    if can(user, "manage_expenses"):
        return True
    claim = doc.claim
    if claim is None or claim.submitted_by_id != user.id:
        return False
    return claim.status == "PENDING" if write else True


def _get_doc(user, pk, write=False):
    try:
        doc = ExpenseDocument.objects.select_related("expense", "claim", "uploaded_by").get(pk=pk)
    except ExpenseDocument.DoesNotExist:
        raise NotFound("Document not found.")
    if not _doc_access(user, doc, write):
        # 404, not 403: don't reveal that someone else's document exists.
        raise NotFound("Document not found.")
    return doc


def _upload_files(request):
    files = request.FILES.getlist("file") or request.FILES.getlist("files")
    if not files:
        raise _bad("file", "Choose a file to upload.")
    return files


def _stream(doc, download):
    try:
        fh = doc.file.open("rb")
    except (FileNotFoundError, OSError):
        raise NotFound("This file is no longer available on the server. Please re-upload it.")
    resp = FileResponse(fh, as_attachment=download or doc.content_type not in services.INLINE_PREVIEW_TYPES,
                        filename=doc.original_name, content_type=doc.content_type)
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, no-store"
    resp["Content-Security-Policy"] = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"
    return resp


def _doc_filter(request, qs):
    p = request.query_params
    if p.get("expense"):
        qs = qs.filter(expense_id=p["expense"]) if p["expense"].isdigit() else qs.none()
    if p.get("claim"):
        qs = qs.filter(claim_id=p["claim"]) if p["claim"].isdigit() else qs.none()
    if _flag(p.get("unlinked")):
        qs = qs.filter(expense__isnull=True, claim__isnull=True)
    if p.get("doc_type"):
        qs = qs.filter(doc_type=p["doc_type"].upper())
    if p.get("kind"):  # image | pdf | sheet
        kinds = {"image": Q(content_type__startswith="image/"), "pdf": Q(content_type="application/pdf"),
                 "sheet": Q(content_type__in=["text/csv", "application/vnd.ms-excel",
                                              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"])}
        if p["kind"] not in kinds:
            raise _bad("kind", "Use image, pdf or sheet.")
        qs = qs.filter(kinds[p["kind"]])
    if (d := _date_param(p, "from")):
        qs = qs.filter(uploaded_at__date__gte=d)
    if (d := _date_param(p, "to")):
        qs = qs.filter(uploaded_at__date__lte=d)
    if p.get("q"):
        q = p["q"].strip()
        qs = qs.filter(Q(original_name__icontains=q) | Q(expense__title__icontains=q) | Q(expense__vendor_name__icontains=q)
                       | Q(expense__invoice_number__icontains=q))
    return qs


class DocumentListCreateAPIView(APIView):
    """Admin document library.
    GET  /api/expenses/documents/?expense= &claim= &unlinked=1 &kind= &doc_type= &q= &from= &to= &page=
    POST /api/expenses/documents/   multipart: file (repeatable), expense?, claim?, doc_type?, allow_duplicate?"""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        qs = _doc_filter(request, ExpenseDocument.objects.select_related("uploaded_by", "expense", "claim"))
        extra = {"request": request}
        resp = paginate(request, qs, DocumentDetailSerializer, extra)
        return resp

    def post(self, request):
        expense = claim = None
        if request.data.get("expense"):
            expense = Expense.objects.filter(pk=request.data["expense"]).first() if str(request.data["expense"]).isdigit() else None
            if not expense:
                raise _bad("expense", "Expense not found.")
        if request.data.get("claim"):
            claim = ExpenseClaim.objects.filter(pk=request.data["claim"]).first() if str(request.data["claim"]).isdigit() else None
            if not claim:
                raise _bad("claim", "Claim not found.")
        if expense and claim:
            raise _bad("claim", "A document belongs to an expense or a claim, not both.")
        doc_type = (request.data.get("doc_type") or "INVOICE").upper()
        if doc_type not in dict(ExpenseDocument.TYPE_CHOICES):
            raise _bad("doc_type", "Use INVOICE, RECEIPT or OTHER.")
        files = _upload_files(request)
        # Validate everything first so a bad file never leaves a half-uploaded batch.
        checked = [(f, *services.validate_document(f)) for f in files]
        dups = []
        for f, _name, _ct, digest in checked:
            dups += [{**d, "file": f.name} for d in services.find_duplicate_files(digest)]
        if dups and not _flag(request.data.get("allow_duplicate")):
            return Response({"detail": "This file has already been uploaded.", "code": "duplicate_file",
                             "duplicates": dups}, status=409)
        created = [services.create_document(request.user, f, expense=expense, claim=claim, doc_type=doc_type)
                   for f, *_ in checked]
        return Response({"documents": ExpenseDocumentSerializer(created, many=True).data, "duplicates": dups}, status=201)


class DocumentDetailAPIView(APIView):
    """GET meta · PATCH (doc_type / link to expense / file=replace) · DELETE.
    Staff may touch only documents on their own PENDING claim."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request, pk):
        return Response(DocumentDetailSerializer(_get_doc(request.user, pk), context={"request": request}).data)

    def patch(self, request, pk):
        doc = _get_doc(request.user, pk, write=True)
        is_admin = can(request.user, "manage_expenses")
        if "doc_type" in request.data:
            t = str(request.data["doc_type"]).upper()
            if t not in dict(ExpenseDocument.TYPE_CHOICES):
                raise _bad("doc_type", "Use INVOICE, RECEIPT or OTHER.")
            if t != doc.doc_type:
                services.audit(request.user, "DOCUMENT", doc.id, "DOC_UPDATE", f"Changed type of {doc.original_name} to {t}",
                               expense_id=doc.expense_id, claim_id=doc.claim_id)
            doc.doc_type = t
        if "expense" in request.data:
            if not is_admin:
                raise PermissionDenied("Only an admin can link documents to expenses.")
            raw = request.data["expense"]
            if raw in (None, "", "null"):
                target = None
            else:
                target = Expense.objects.filter(pk=raw).first() if str(raw).isdigit() else None
                if not target:
                    raise _bad("expense", "Expense not found.")
            if doc.claim_id and target:
                raise _bad("expense", "This document is attached to a staff claim.")
            if target and target.documents.exclude(pk=doc.pk).count() >= settings.EXPENSE_DOCUMENT_MAX_PER_RECORD:
                raise _bad("expense", "That expense already has the maximum number of documents.")
            if target != doc.expense:
                services.audit(request.user, "DOCUMENT", doc.id, "DOC_LINK",
                               f"{'Linked' if target else 'Unlinked'} {doc.original_name}"
                               + (f' to "{target.title}"' if target else ""),
                               expense_id=(target.id if target else doc.expense_id))
            doc.expense = target
        doc.save()
        if request.FILES.get("file"):
            services.replace_document_file(request.user, doc, request.FILES["file"])
        doc.refresh_from_db()
        return Response(DocumentDetailSerializer(doc, context={"request": request}).data)

    def delete(self, request, pk):
        doc = _get_doc(request.user, pk, write=True)
        services.delete_document(request.user, doc)
        return Response(status=204)


class DocumentFileAPIView(APIView):
    """GET /api/expenses/documents/<id>/file/[?download=1]  - streams the private file."""

    authentication_classes = LINK_AUTH
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        doc = _get_doc(request.user, pk)
        download = _flag(request.query_params.get("download"))
        if download:
            services.audit(request.user, "DOCUMENT", doc.id, "DOC_DOWNLOAD", f"Downloaded {doc.original_name}",
                           expense_id=doc.expense_id, claim_id=doc.claim_id)
        return _stream(doc, download)


class LegacyReceiptAPIView(APIView):
    """Protected access to the pre-existing single `receipt` file on expenses / claims."""

    authentication_classes = LINK_AUTH
    permission_classes = [IsAuthenticated]

    def get(self, request, pk, kind="expense"):
        if kind == "claim":
            obj = ExpenseClaim.objects.filter(pk=pk).first()
            ok = obj and (can(request.user, "manage_expenses") or obj.submitted_by_id == request.user.id)
        else:
            obj = Expense.objects.filter(pk=pk).first()
            ok = obj and can(request.user, "manage_expenses")
        if not ok or not obj.receipt:
            raise NotFound("Receipt not found.")
        try:
            fh = obj.receipt.open("rb")
        except (FileNotFoundError, OSError):
            raise NotFound("This file is no longer available on the server.")
        name = obj.receipt.name.rsplit("/", 1)[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        ctype = services.ALLOWED_EXTENSIONS.get(ext, "application/octet-stream")
        resp = FileResponse(fh, as_attachment=ctype not in services.INLINE_PREVIEW_TYPES, filename=name, content_type=ctype)
        resp["X-Content-Type-Options"] = "nosniff"
        resp["Cache-Control"] = "private, no-store"
        return resp


class ClaimDocumentsAPIView(APIView):
    """Staff: GET/POST /api/expenses/claims/<id>/documents/ for their OWN claim (upload while PENDING)."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def _claim(self, request, pk):
        qs = ExpenseClaim.objects.all() if can(request.user, "manage_expenses") else ExpenseClaim.objects.filter(submitted_by=request.user)
        claim = qs.filter(pk=pk).first()
        if not claim:
            raise NotFound("Claim not found.")
        return claim

    def get(self, request, pk):
        claim = self._claim(request, pk)
        return Response(ExpenseDocumentSerializer(claim.documents.select_related("uploaded_by"), many=True).data)

    def post(self, request, pk):
        claim = self._claim(request, pk)
        if claim.status != "PENDING" and not can(request.user, "manage_expenses"):
            raise _bad("claim", "Documents can only be added while the claim is pending.")
        files = _upload_files(request)
        checked = [(f, *services.validate_document(f)) for f in files]
        doc_type = (request.data.get("doc_type") or "RECEIPT").upper()
        if doc_type not in dict(ExpenseDocument.TYPE_CHOICES):
            doc_type = "RECEIPT"
        created = [services.create_document(request.user, f, claim=claim, doc_type=doc_type) for f, *_ in checked]
        return Response({"documents": ExpenseDocumentSerializer(created, many=True).data}, status=201)


class DocumentZipAPIView(APIView):
    """GET /api/expenses/documents/zip/?ids=1,2,3 (expense ids) or ?document_ids=4,5
    Bundles the selected documents into one ZIP, plus a manifest.csv."""

    authentication_classes = LINK_AUTH
    permission_classes = PERMS
    MAX_BYTES = 150 * 1024 * 1024

    def get(self, request):
        p = request.query_params
        ids = [int(i) for i in (p.get("ids") or "").split(",") if i.strip().isdigit()]
        dids = [int(i) for i in (p.get("document_ids") or "").split(",") if i.strip().isdigit()]
        if not ids and not dids:
            raise _bad("ids", "Select at least one expense or document.")
        qs = ExpenseDocument.objects.select_related("expense", "claim")
        qs = qs.filter(Q(expense_id__in=ids) | Q(pk__in=dids))
        docs = list(qs.order_by("expense_id", "id"))
        if not docs:
            raise NotFound("The selected expenses have no documents.")
        if sum(d.size for d in docs) > self.MAX_BYTES:
            raise _bad("ids", "The selection is larger than 150 MB. Select fewer expenses.")
        buf = io.BytesIO()
        manifest = [["Expense ID", "Expense", "Vendor", "Invoice No", "Date", "Amount", "File", "Status"]]
        used = set()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for d in docs:
                e = d.expense
                folder = (f"{e.id}-{re.sub(r'[^A-Za-z0-9._-]+', '_', e.title)[:40]}" if e else
                          (f"claim-{d.claim_id}" if d.claim_id else "unlinked"))
                path, n = f"{folder}/{d.original_name}", 1
                while path in used:
                    base, dot, ext = d.original_name.rpartition(".")
                    path = f"{folder}/{base or ext}_{n}{dot}{ext if base else ''}"
                    n += 1
                used.add(path)
                try:
                    with d.file.open("rb") as fh:
                        z.writestr(path, fh.read())
                    status = "included"
                except (FileNotFoundError, OSError):
                    status = "MISSING on server"
                manifest.append([_safe_cell(x) for x in [e.id if e else "", e.title if e else "", e.vendor_name if e else "",
                                 e.invoice_number if e else "", e.date.isoformat() if e else "",
                                 str(e.amount) if e else "", path, status]])
            sheet = io.StringIO()
            csv.writer(sheet).writerows(manifest)
            z.writestr("manifest.csv", "\ufeff" + sheet.getvalue())
        services.audit(request.user, "DOCUMENT", None, "DOC_ZIP", f"Exported {len(docs)} document(s) as ZIP",
                       {"expense_ids": ids, "document_ids": dids, "count": len(docs)})
        resp = HttpResponse(buf.getvalue(), content_type="application/zip")
        resp["Content-Disposition"] = 'attachment; filename="expense-documents.zip"'
        resp["Cache-Control"] = "private, no-store"
        return resp


# whitelisted targets for signed links
_LINKABLE = [
    re.compile(r"^/api/expenses/documents/\d+/file/$"),
    re.compile(r"^/api/expenses/documents/zip/$"),
    re.compile(r"^/api/expenses/export/$"),
    re.compile(r"^/api/expenses/\d+/receipt/$"),
    re.compile(r"^/api/expenses/claims/\d+/receipt/$"),
]


class SignedLinkAPIView(APIView):
    """POST /api/expenses/link/ {"path": "/api/expenses/export/", "params": {"format": "xlsx"}}
    -> {"url": "https://.../api/expenses/export/?format=xlsx&t=<token>", "expires_in": 300}

    Lets the app hand a file or export to the OS browser/viewer without putting the
    API token in a URL. The token is bound to the user and the exact path, expires
    in minutes, and the target view re-checks permissions on every request."""

    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from urllib.parse import urlencode

        path = str(request.data.get("path", ""))
        if not any(rx.match(path) for rx in _LINKABLE):
            raise _bad("path", "This path cannot be shared as a link.")
        params = request.data.get("params") or {}
        if not isinstance(params, dict):
            raise _bad("params", "params must be an object.")
        params = {str(k): str(v) for k, v in params.items() if k != "t" and v not in (None, "")}
        token = services.make_link_token(request.user, path)
        url = request.build_absolute_uri(path) + "?" + urlencode({**params, "t": token})
        return Response({"url": url, "expires_in": settings.EXPENSE_LINK_TTL_SECONDS})


class InvoiceExtractAPIView(APIView):
    """POST /api/expenses/documents/extract/  multipart: file   (nothing is stored)
    or POST /api/expenses/documents/<id>/extract/ for an already-uploaded document.
    Returns suggested fields + warnings + possible duplicates. The user confirms before saving."""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, pk=None):
        if pk:
            doc = _get_doc(request.user, pk)
            try:
                upload = doc.file.open("rb")
            except (FileNotFoundError, OSError):
                raise NotFound("This file is no longer available on the server.")
            ext = doc.original_name.rsplit(".", 1)[-1].lower()
            digest, exclude_doc = doc.sha256, doc.id
        else:
            files = _upload_files(request)
            upload = files[0]
            _name, _ct, digest = services.validate_document(upload)
            ext = _name.rsplit(".", 1)[-1].lower()
            exclude_doc = None
        try:
            text = services.extract_text(upload, ext)
        except services.OCRUnavailable as e:
            return Response({"available": False, "detail": f"{e} Enter the details manually.", "fields": {}, "warnings": [],
                             "duplicates": services.find_duplicate_files(digest, exclude_doc)}, status=200)
        finally:
            if pk:
                upload.close()
        parsed = services.parse_invoice_text(text)
        f = parsed["fields"]
        from decimal import Decimal

        dups = services.find_duplicate_files(digest, exclude_doc)
        dups += services.find_duplicate_expenses(
            invoice_number=f.get("invoice_number", ""), vendor_gstin=f.get("vendor_gstin", ""),
            vendor_name=f.get("vendor_name", ""),
            amount=Decimal(f["amount"]) if f.get("amount") else None,
            on_date=parse_date(f["invoice_date"]) if f.get("invoice_date") else None, title=f.get("vendor_name", ""))
        return Response({"available": True, "has_text": bool(text.strip()), **parsed, "duplicates": dups,
                         "detail": "" if text.strip() else "No readable text found. Enter the details manually."})


class DuplicateCheckAPIView(APIView):
    """GET /api/expenses/check-duplicate/?invoice_number=&vendor_gstin=&vendor_name=&amount=&date=&exclude="""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        p = request.query_params
        dups = services.find_duplicate_expenses(
            invoice_number=p.get("invoice_number", ""), vendor_gstin=p.get("vendor_gstin", ""),
            vendor_name=p.get("vendor_name", ""), amount=_decimal_param(p, "amount"), on_date=_date_param(p, "date"),
            title=p.get("title", ""), exclude_id=int(p["exclude"]) if p.get("exclude", "").isdigit() else None)
        return Response({"duplicates": dups, "blocking": any(d["strength"] == "STRONG" for d in dups)})


# ================================================================== budgets
class BudgetListCreateAPIView(APIView):
    """GET /budgets/ project-wise spend vs budget · POST /budgets/ {project, amount, alert_percent} (upsert)"""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        return Response(services.budget_rows())

    def post(self, request):
        existing = ProjectBudget.objects.filter(project_id=request.data.get("project")).first() \
            if str(request.data.get("project", "")).isdigit() else None
        ser = ProjectBudgetSerializer(existing, data=request.data, partial=existing is not None)
        ser.is_valid(raise_exception=True)
        old = str(existing.amount) if existing else None
        b = ser.save()
        services.audit(request.user, "BUDGET", b.id, "UPDATE" if existing else "CREATE",
                       f'{"Updated" if existing else "Set"} budget for "{b.project.name}" to {b.amount}',
                       {"old": old, "new": str(b.amount), "alert_percent": b.alert_percent})
        return Response(ProjectBudgetSerializer(b).data, status=200 if existing else 201)


class BudgetDetailAPIView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def delete(self, request, pk):
        b = ProjectBudget.objects.filter(pk=pk).select_related("project").first()
        if not b:
            raise NotFound("Budget not found.")
        services.audit(request.user, "BUDGET", b.id, "DELETE", f'Removed budget for "{b.project.name}"')
        b.delete()
        return Response(status=204)


# ================================================================ recurring
class RecurringListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = RecurringExpenseSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS
    pagination_class = None
    queryset = RecurringExpense.objects.select_related("project")

    def perform_create(self, serializer):
        r = serializer.save(created_by=self.request.user)
        services.audit(self.request.user, "RECURRING", r.id, "CREATE",
                       f'Created recurring "{r.title}" ({r.get_frequency_display()}, {r.amount})')


class RecurringDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = RecurringExpenseSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS
    queryset = RecurringExpense.objects.select_related("project")

    def perform_update(self, serializer):
        r = serializer.save()
        services.audit(self.request.user, "RECURRING", r.id, "UPDATE",
                       f'Edited recurring "{r.title}"' + ("" if r.is_active else " (paused)"))

    def perform_destroy(self, instance):
        services.audit(self.request.user, "RECURRING", instance.id, "DELETE", f'Deleted recurring "{instance.title}"')
        instance.delete()  # already-generated expenses stay (FK is SET_NULL)


class RecurringRunAPIView(APIView):
    """POST /recurring/run/ - generate every due entry now (idempotent)."""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def post(self, request):
        created = services.run_recurring(user=request.user)
        return Response({"created": len(created), "expenses": ExpenseSerializer(created, many=True, context={"request": request}).data})


# ================================================================== alerts
class AlertsAPIView(APIView):
    """GET /alerts/ - missing invoices, budget warnings, duplicate invoices, upcoming recurring."""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        missing = services.missing_invoice_qs().select_related("project").order_by("-date", "-id")
        rows = services.budget_rows()
        today = timezone.localdate()
        soon = RecurringExpense.objects.filter(is_active=True, next_run__lte=today + timedelta(days=7))
        return Response({
            "missing_invoice": {"count": missing.count(), "items": [
                {"id": e.id, "title": e.title, "amount": str(e.amount), "date": e.date.isoformat(),
                 "category": e.category, "project_name": e.project.name if e.project else None,
                 "days_old": (today - e.date).days} for e in missing[:50]]},
            "budget": [r for r in rows if r["status"] in ("WARNING", "OVER")],
            "duplicate_invoices": services.duplicate_groups(),
            "recurring_due": RecurringExpenseSerializer(soon, many=True).data,
        })


# =================================================================== audit
class AuditLogAPIView(APIView):
    """GET /audit/?expense= &claim= &entity_type= &action= &q= &from= &to= &page="""

    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        p = request.query_params
        qs = ExpenseAuditLog.objects.all()
        if p.get("expense", "").isdigit():
            qs = qs.filter(Q(expense_id=p["expense"]) | Q(entity_type="EXPENSE", entity_id=p["expense"]))
        if p.get("claim", "").isdigit():
            qs = qs.filter(Q(claim_id=p["claim"]) | Q(entity_type="CLAIM", entity_id=p["claim"]))
        if p.get("entity_type"):
            qs = qs.filter(entity_type=p["entity_type"].upper())
        if p.get("action"):
            qs = qs.filter(action__startswith=p["action"].upper())
        if p.get("q"):
            qs = qs.filter(Q(summary__icontains=p["q"]) | Q(actor_name__icontains=p["q"]))
        if (d := _date_param(p, "from")):
            qs = qs.filter(created_at__date__gte=d)
        if (d := _date_param(p, "to")):
            qs = qs.filter(created_at__date__lte=d)
        return paginate(request, qs, AuditLogSerializer, default_size=30, cap=200)
