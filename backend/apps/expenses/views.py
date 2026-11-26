from datetime import date

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework import generics
from rest_framework.parsers import FormParser, MultiPartParser, JSONParser
from rest_framework.authentication import TokenAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import capability

from .models import Expense, ExpenseClaim
from .serializers import ExpenseClaimSerializer, ExpenseSerializer

PERMS = [IsAuthenticated, capability("manage_expenses")]


def filtered(request, qs=None):
    """Optional filters: ?category= ?project= ?from=YYYY-MM-DD ?to=YYYY-MM-DD ?q="""
    qs = Expense.objects.select_related("project", "created_by") if qs is None else qs
    p = request.query_params
    if p.get("category"):
        qs = qs.filter(category=p["category"])
    if p.get("project"):
        qs = qs.filter(project_id=p["project"])
    if p.get("from"):
        qs = qs.filter(date__gte=p["from"])
    if p.get("to"):
        qs = qs.filter(date__lte=p["to"])
    if p.get("q"):
        qs = qs.filter(Q(title__icontains=p["q"]) | Q(notes__icontains=p["q"]))
    return qs


class ExpenseListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = ExpenseSerializer
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get_queryset(self):
        return filtered(self.request)

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class ExpenseDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ExpenseSerializer
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS
    queryset = Expense.objects.select_related("project", "created_by")


def _total(qs):
    return float(qs.aggregate(t=Sum("amount"))["t"] or 0)


def _breakdown(qs):
    rows = (
        qs.values("category")
        .annotate(total=Sum("amount"), count=Count("id"))
        .order_by("-total")
    )
    return [
        {"category": r["category"], "total": float(r["total"]), "count": r["count"]}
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
        )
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
        qs = ExpenseClaim.objects.select_related("submitted_by", "reviewed_by", "project")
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
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        return Response([{"key": key, "label": label} for key, label in Expense.CATEGORY_CHOICES])


class ExpenseExportAPIView(APIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = PERMS

    def get(self, request):
        qs = filtered(request).select_related("created_by")
        fmt = request.query_params.get("format", "csv").lower()
        headers = ["Expense ID", "Employee", "Category", "Description", "Amount", "Date", "Payment Method", "Notes"]
        rows = [[e.id, e.created_by.username if e.created_by else "", e.get_category_display(), e.title, str(e.amount), e.date.isoformat(), e.get_payment_method_display(), e.notes] for e in qs]
        if fmt == "csv":
            import csv
            from django.http import HttpResponse
            response = HttpResponse(content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = 'attachment; filename="office-expenses.csv"'
            response.write("\ufeff")
            writer = csv.writer(response); writer.writerow(headers); writer.writerows(rows)
            return response
        from io import BytesIO
        output = BytesIO()
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill, Alignment
            wb = Workbook(); ws = wb.active; ws.title = "Expenses"
            ws.append(headers)
            for row in rows: ws.append(row)
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="244A83")
                cell.alignment = Alignment(horizontal="center")
            for col in ws.columns:
                letter = col[0].column_letter
                ws.column_dimensions[letter].width = min(max(max(len(str(c.value or "")) for c in col) + 2, 14), 38)
            wb.save(output)
            from django.http import HttpResponse
            response = HttpResponse(output.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            response["Content-Disposition"] = 'attachment; filename="office-expenses.xlsx"'
            return response
        if fmt == "pdf":
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
            from reportlab.lib.styles import getSampleStyleSheet
            doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=24, leftMargin=24, topMargin=24, bottomMargin=24)
            table = Table([headers] + rows, repeatRows=1)
            table.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), colors.HexColor("#244A83")), ("TEXTCOLOR", (0,0), (-1,0), colors.white), ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"), ("FONTSIZE", (0,0), (-1,-1), 8), ("GRID", (0,0), (-1,-1), .35, colors.HexColor("#DCE3ED")), ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F4F7FB")]), ("VALIGN", (0,0), (-1,-1), "MIDDLE")]))
            doc.build([Paragraph("OfficeTracker — Expense Report", getSampleStyleSheet()["Title"]), Spacer(1, 12), table])
            from django.http import HttpResponse
            response = HttpResponse(output.getvalue(), content_type="application/pdf")
            response["Content-Disposition"] = 'attachment; filename="office-expenses.pdf"'
            return response
        raise DRFValidationError({"format": "Use csv, xlsx or pdf."})
