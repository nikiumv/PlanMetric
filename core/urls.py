from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('index.html', views.index),
    path('upload.html', views.upload_page, name='upload'),
    path('processing.html', views.processing_page, name='processing'),
    path('results.html', views.results_page, name='results'),
    path('check.html', views.check_page, name='check'),
    path('library.html', views.library_page, name='library'),
    path('projects.html', views.projects_page, name='projects'),
    path('health/', views.health, name='health'),
    path('api/projects/', views.api_projects, name='api_projects'),
    path('api/projects/<int:pk>/', views.api_project_detail, name='api_project_detail'),
    path('api/projects/<int:pk>/export/', views.api_project_export, name='api_project_export'),
    path('health/', views.health, name='health'),
]