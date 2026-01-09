from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('login/', views.login, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('signup/', views.signup_view, name='signup'),
    path('theatre/', views.theatre, name='theatre'),
    path('seat/', views.seat, name='seat'),
    path('lock_seats/', views.lock_seats, name='lock_seats'),
    path('unlock_seats/', views.unlock_seats, name='unlock_seats'),
    path('confirmation/', views.confirmation, name='confirmation'),
    path('download/<str:booking_id>/', views.download_ticket, name='download_ticket'),
    path('admin_login/', views.admin_login, name='admin_login'),
    path('admin_dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path('payment/', views.payment, name='payment'),
]
