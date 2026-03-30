from django.urls import path
from ingestion import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("trigger/", views.trigger, name="trigger"),
    path("ask/", views.ask_qa, name="ask_qa"),
    path("data/<int:record_id>/", views.view_data, name="view_data"),
    path("delete/<int:record_id>/", views.delete_record, name="delete_record"),
]
