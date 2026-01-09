from django.db import models
from django.contrib.auth.models import User
import uuid

# Create your models here.
class user(models.Model):
    username = models.CharField(max_length=100)
    email = models.EmailField()
    mobile= models.CharField(max_length=15, null=True, blank=True)
    password = models.CharField(max_length=100)

    def __str__(self):
        return self.username
    
class movie(models.Model):
    title = models.CharField(max_length=200)
    language = models.CharField(max_length=50)
    duration = models.CharField(max_length=50)
    image = models.ImageField(upload_to='movies/', null=True, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.title

class City(models.Model):
    name = models.CharField(max_length=100)
    
    def __str__(self):
        return self.name    
        
class theatre(models.Model):
    name = models.CharField(max_length=200)
    city = models.ForeignKey(City, on_delete=models.CASCADE)
    address = models.TextField()
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name
    


    def __str__(self):
        return self.name


class Show(models.Model):
    movie = models.ForeignKey(movie, on_delete=models.CASCADE)
    theatre = models.ForeignKey(theatre, on_delete=models.CASCADE)
    start_time = models.DateTimeField()
    price = models.DecimalField(max_digits=8, decimal_places=2, default=0.0)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.movie.title} @ {self.theatre.name} - {self.start_time}"


class Booking(models.Model):
    booking_id = models.CharField(max_length=20, unique=True, default=uuid.uuid4().hex[:12])
    show = models.ForeignKey(Show, on_delete=models.CASCADE)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    seats = models.CharField(max_length=200)  # comma-separated seat codes
    total_price = models.DecimalField(max_digits=8, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    def seat_list(self):
        return [s.strip() for s in self.seats.split(',') if s.strip()]

    def __str__(self):
        return f"{self.booking_id} ({self.show})"


class SeatBooking(models.Model):
    """Represents a single seat reserved/booked for a show.

    We store one row per (show, seat) and enforce a DB-level uniqueness
    constraint to avoid double-booking across concurrent requests.
    """
    show = models.ForeignKey(Show, on_delete=models.CASCADE, related_name='seat_bookings')
    seat = models.CharField(max_length=10)
    booking = models.ForeignKey('Booking', on_delete=models.CASCADE, null=True, blank=True, related_name='seat_items')
    created_at = models.DateTimeField(auto_now_add=True)

    
    class SeatStatus(models.TextChoices):
        AVAILABLE = 'available', 'Available'
        LOCKED = 'locked', 'Locked'
        BOOKED = 'booked', 'Booked'

    status = models.CharField(
        max_length=20,
        choices=SeatStatus.choices,
        default=SeatStatus.AVAILABLE
    )
    locked_until = models.DateTimeField(null=True, blank=True)
    locked_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='locked_seats')

    class Meta:
        unique_together = ('show', 'seat')

    def __str__(self):
        return f"{self.seat} @ {self.show} ({self.status})"


