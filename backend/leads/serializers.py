from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.accounts.permissions import get_role

from .models import Lead, LeadActivity

User = get_user_model()


class LeadActivitySerializer(serializers.ModelSerializer):
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = LeadActivity
        fields = ['id', 'activity_type', 'message', 'created_by',
                  'created_by_name', 'created_at', 'metadata']
        read_only_fields = fields

    def get_created_by_name(self, obj):
        return obj.created_by.get_username() if obj.created_by_id else None


class LeadSerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.SerializerMethodField()
    converted_client_name = serializers.SerializerMethodField()
    converted_project_name = serializers.SerializerMethodField()
    converted_by_name = serializers.SerializerMethodField()
    status_label = serializers.CharField(source='get_status_display', read_only=True)
    source_label = serializers.CharField(source='get_source_display', read_only=True)

    class Meta:
        model = Lead
        fields = [
            'id', 'name', 'company_name', 'phone', 'whatsapp', 'email',
            'website', 'address', 'industry', 'client_type', 'source',
            'source_label', 'interested_service', 'status', 'status_label',
            'assigned_to', 'assigned_to_name', 'estimated_budget',
            'requirements', 'notes', 'created_at', 'updated_at',
            'converted_client', 'converted_client_name', 'converted_project',
            'converted_project_name', 'converted_at', 'converted_by',
            'converted_by_name',
        ]
        read_only_fields = [
            'created_at', 'updated_at', 'converted_client', 'converted_project',
            'converted_at', 'converted_by',
        ]

    def get_assigned_to_name(self, obj):
        return obj.assigned_to.get_username() if obj.assigned_to_id else None

    def get_converted_client_name(self, obj):
        c = obj.converted_client
        return getattr(c, 'company_name', None) or str(c) if c else None

    def get_converted_project_name(self, obj):
        p = obj.converted_project
        return getattr(p, 'name', None) or str(p) if p else None

    def get_converted_by_name(self, obj):
        return obj.converted_by.get_username() if obj.converted_by_id else None

    def validate_status(self, value):
        inst = self.instance
        if value == Lead.Status.CONVERTED and not (inst and inst.status == value):
            raise serializers.ValidationError(
                'Use the Convert to Client action to convert a lead.')
        if inst and inst.status == Lead.Status.CONVERTED and value != inst.status:
            raise serializers.ValidationError(
                'A converted lead cannot be moved back to another status.')
        return value

    def validate(self, attrs):
        inst = self.instance
        if inst and inst.is_converted:
            locked = {'name', 'company_name', 'phone', 'email', 'status'}
            changed = [k for k in attrs
                       if k in locked and getattr(inst, k) != attrs[k]]
            if changed:
                raise serializers.ValidationError(
                    'This lead is already converted and can no longer be edited.')
        return attrs

    def validate_assigned_to(self, user):
        if user is not None and not user.is_active:
            raise serializers.ValidationError('This user is inactive.')
        return user


class LeadDetailSerializer(LeadSerializer):
    activities = LeadActivitySerializer(many=True, read_only=True)

    class Meta(LeadSerializer.Meta):
        fields = LeadSerializer.Meta.fields + ['activities']


class ActivityCreateSerializer(serializers.Serializer):
    activity_type = serializers.ChoiceField(
        choices=[LeadActivity.Type.NOTE, LeadActivity.Type.FOLLOW_UP],
        default=LeadActivity.Type.NOTE)
    message = serializers.CharField(max_length=2000)


# ------------------------------------------------------------- conversion

class ConvertClientSerializer(serializers.Serializer):
    company_name = serializers.CharField(max_length=200)
    contact_person = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default='')
    client_type = serializers.ChoiceField(
        choices=Lead.ClientType.choices, default=Lead.ClientType.COMPANY)
    email = serializers.EmailField(required=False, allow_blank=True, default='')
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default='')
    whatsapp = serializers.CharField(max_length=30, required=False, allow_blank=True, default='')
    website = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    address = serializers.CharField(required=False, allow_blank=True, default='')
    industry = serializers.CharField(max_length=120, required=False, allow_blank=True, default='')
    service_type = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')

    def validate_company_name(self, v):
        v = v.strip()
        if not v:
            raise serializers.ValidationError('Client / company name is required.')
        return v


class ConvertProjectSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, default='')
    project_type = serializers.CharField(max_length=120, required=False, allow_blank=True, default='')
    service_category = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    start_date = serializers.DateField(required=False, allow_null=True, default=None)
    deadline = serializers.DateField(required=False, allow_null=True, default=None)
    budget = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True,
        min_value=0, default=None)
    priority = serializers.ChoiceField(
        choices=['LOW', 'MEDIUM', 'HIGH', 'URGENT'], default='MEDIUM')
    project_manager = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(is_active=True), required=False,
        allow_null=True, default=None)
    team_members = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(is_active=True), many=True,
        required=False, default=list)

    def validate_name(self, v):
        v = v.strip()
        if not v:
            raise serializers.ValidationError('Project name is required.')
        return v

    def validate_project_manager(self, user):
        if user is not None and get_role(user) != 'MANAGER':
            raise serializers.ValidationError('Project manager must have the Manager role.')
        return user

    def validate_team_members(self, users):
        bad = [u.get_username() for u in users if get_role(u) == 'SUPER_ADMIN']
        if bad:
            raise serializers.ValidationError(
                'Super admins cannot be added as team members: ' + ', '.join(bad))
        return users

    def validate(self, attrs):
        s, d = attrs.get('start_date'), attrs.get('deadline')
        if s and d and d < s:
            raise serializers.ValidationError(
                {'deadline': 'Deadline cannot be before the start date.'})
        return attrs


class ConvertOptionsSerializer(serializers.Serializer):
    create_project = serializers.BooleanField(default=False)
    transfer_notes = serializers.BooleanField(default=True)


class ConvertSerializer(serializers.Serializer):
    client = ConvertClientSerializer(required=False)
    existing_client_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    allow_duplicate = serializers.BooleanField(default=False)
    options = ConvertOptionsSerializer(required=False)
    project = ConvertProjectSerializer(required=False)

    def validate(self, attrs):
        attrs.setdefault('options', {'create_project': False, 'transfer_notes': True})
        opts = attrs['options']
        if not attrs.get('existing_client_id') and not attrs.get('client'):
            raise serializers.ValidationError({'client': 'Client details are required.'})
        if opts.get('create_project') and not attrs.get('project'):
            raise serializers.ValidationError({'project': 'Project details are required.'})
        return attrs
