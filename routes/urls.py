
from django.urls import path
from . import views
urlpatterns = [
    path('optimize-route/', views.RouteOptimizer.as_view(), name='optimize_route'),
]
