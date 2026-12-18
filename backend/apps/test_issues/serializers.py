import base64
import binascii

from rest_framework import serializers

from .models import TestIssue

MAX_SCREENSHOT_BYTES = 2 * 1024 * 1024  # 2 MB after decoding
ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp"}


class TestIssueSerializer(serializers.ModelSerializer):
    reported_by_name = serializers.CharField(
        source="reported_by.username", read_only=True, default=None
    )
    project_name = serializers.CharField(source="project.name", read_only=True)
    has_screenshot = serializers.SerializerMethodField()

    # Write-only: the app sends the picture as base64 (optionally a data: URI).
    screenshot_base64 = serializers.CharField(
        write_only=True, required=False, allow_blank=True
    )
    screenshot_mime_type = serializers.CharField(
        write_only=True, required=False, allow_blank=True
    )
    remove_screenshot = serializers.BooleanField(write_only=True, required=False)

    class Meta:
        model = TestIssue
        fields = [
            "id",
            "project",
            "project_name",
            "page",
            "section",
            "current_behavior",
            "requested_change",
            "status",
            "has_screenshot",
            "screenshot_base64",
            "screenshot_mime_type",
            "remove_screenshot",
            "reported_by",
            "reported_by_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "reported_by", "created_at", "updated_at"]

    def get_has_screenshot(self, obj):
        # Loaded (just created / updated / fetched with the image): trust it.
        if "screenshot_data" in obj.__dict__:
            return bool(obj.screenshot_data)
        # Lists skip the (large) image column; the query supplies this flag.
        flag = getattr(obj, "has_shot", None)
        return bool(flag) if flag is not None else bool(obj.screenshot_data)

    def validate_page(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Page is required.")
        return value

    def validate_current_behavior(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Describe the current behavior / issue.")
        return value

    def validate_requested_change(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Describe the requested change.")
        return value

    def validate(self, attrs):
        raw = attrs.pop("screenshot_base64", None)
        mime = (attrs.pop("screenshot_mime_type", "") or "").lower()
        remove = attrs.pop("remove_screenshot", False)

        if raw:
            if raw.startswith("data:"):  # data:image/png;base64,XXXX
                header, _, raw = raw.partition(",")
                mime = mime or header[5:].split(";")[0].lower()
            mime = mime or "image/png"
            if mime == "image/jpg":
                mime = "image/jpeg"
            if mime not in ALLOWED_MIME:
                raise serializers.ValidationError(
                    {"screenshot": "Screenshot must be a PNG, JPG or WEBP image."}
                )
            try:
                decoded = base64.b64decode(raw, validate=True)
            except (binascii.Error, ValueError):
                raise serializers.ValidationError(
                    {"screenshot": "Screenshot data is not valid."}
                )
            if len(decoded) > MAX_SCREENSHOT_BYTES:
                raise serializers.ValidationError(
                    {"screenshot": "Screenshot must be 2 MB or smaller."}
                )
            attrs["screenshot_data"] = raw
            attrs["screenshot_mime"] = mime
        elif remove:
            attrs["screenshot_data"] = ""
            attrs["screenshot_mime"] = ""
        return attrs
