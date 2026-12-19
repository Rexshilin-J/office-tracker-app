from django.urls import path

from . import views

urlpatterns = [
    path('settings/', views.IntegrationSettingsAPIView.as_view()),
    path('settings/test/', views.IntegrationTestAPIView.as_view()),
    path('capi/send/', views.CapiSendAPIView.as_view()),
    path('whatsapp/webhook/', views.whatsapp_webhook),
    path('whatsapp/messages/', views.WhatsAppMessagesAPIView.as_view()),
    path('whatsapp/send/', views.WhatsAppSendAPIView.as_view()),
    path('meta/leads/webhook/', views.meta_leads_webhook),
]
