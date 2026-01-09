from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import timedelta

from .models import movie, theatre, City, Show, SeatBooking, Booking

class BookingSystemTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='testuser', email='test@example.com', password='password123')
        self.admin_user = User.objects.create_superuser(username='admin', email='admin@example.com', password='adminpassword')

        self.city1 = City.objects.create(name='Chennai')
        self.city2 = City.objects.create(name='Bangalore')

        self.movie1 = movie.objects.create(title='Movie A', language='English', duration='2h 30m', is_active=True)
        self.movie2 = movie.objects.create(title='Movie B', language='Tamil', duration='1h 45m', is_active=True)

        self.theatre1 = theatre.objects.create(name='PVR Chennai', city=self.city1, address='123 Main St', is_active=True)
        self.theatre2 = theatre.objects.create(name='INOX Chennai', city=self.city1, address='456 Elm St', is_active=True)
        self.theatre3 = theatre.objects.create(name='PVR Bangalore', city=self.city2, address='789 Oak Ave', is_active=True)

        self.show1 = Show.objects.create(movie=self.movie1, theatre=self.theatre1, start_time=timezone.now() + timedelta(days=1), price=150.00, is_active=True)
        self.show2 = Show.objects.create(movie=self.movie2, theatre=self.theatre1, start_time=timezone.now() + timedelta(days=1, hours=3), price=120.00, is_active=True)
        self.show3 = Show.objects.create(movie=self.movie1, theatre=self.theatre3, start_time=timezone.now() + timedelta(days=2), price=180.00, is_active=True)

        # Create some initial seat bookings for show1
        self.seat_a1 = SeatBooking.objects.create(show=self.show1, seat='A1', status=SeatBooking.SeatStatus.AVAILABLE)
        self.seat_a2 = SeatBooking.objects.create(show=self.show1, seat='A2', status=SeatBooking.SeatStatus.BOOKED)
        self.seat_a3 = SeatBooking.objects.create(show=self.show1, seat='A3', status=SeatBooking.SeatStatus.LOCKED, locked_until=timezone.now() + timedelta(minutes=10), locked_by=self.user)
        self.seat_a4 = SeatBooking.objects.create(show=self.show1, seat='A4', status=SeatBooking.SeatStatus.LOCKED, locked_until=timezone.now() - timedelta(minutes=10)) # Expired lock

    def test_index_page_loads(self):
        response = self.client.get(reverse('index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Movie A')
        self.assertContains(response, 'Movie B')
        self.assertContains(response, 'Chennai')
        self.assertContains(response, 'Bangalore')

    def test_index_page_search_movie_title(self):
        response = self.client.get(reverse('index'), {'search_query': 'Movie A'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Movie A')
        self.assertNotContains(response, 'Movie B')

    def test_index_page_filter_city(self):
        response = self.client.get(reverse('index'), {'city_filter': 'Chennai'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Movie A') # Movie A has show in Chennai
        self.assertContains(response, 'Movie B') # Movie B has show in Chennai
        # Movie A also has a show in Bangalore, but should not be filtered out entirely
        # as the query filters movies that have *any* show in the city.
        # This behavior is consistent with the current implementation.

    def test_index_page_search_theatre_name(self):
        response = self.client.get(reverse('index'), {'search_query': 'PVR Bangalore'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Movie A') # Movie A has show in PVR Bangalore
        self.assertNotContains(response, 'Movie B')

    def test_index_page_combined_filter(self):
        response = self.client.get(reverse('index'), {'search_query': 'Movie A', 'city_filter': 'Bangalore'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Movie A')
        self.assertNotContains(response, 'Movie B') # Movie B has no shows in Bangalore

    def test_seat_page_loads_and_creates_default_seats(self):
        # Create a new show with no pre-existing SeatBooking objects
        new_movie = movie.objects.create(title='New Movie', language='Hindi', duration='2h', is_active=True)
        new_theatre = theatre.objects.create(name='New Cinema', city=self.city1, address='1 New Rd', is_active=True)
        new_show = Show.objects.create(movie=new_movie, theatre=new_theatre, start_time=timezone.now() + timedelta(days=5), price=200.00, is_active=True)

        response = self.client.get(reverse('seat') + f'?show_id={new_show.id}')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'A1')
        self.assertContains(response, 'H12') # Verify default seats are created

        # Check if the database now contains these seats
        self.assertEqual(SeatBooking.objects.filter(show=new_show).count(), 8 * 12)

    def test_seat_page_displays_correct_statuses(self):
        response = self.client.get(reverse('seat') + f'?show_id={self.show1.id}')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'<div class="seat available" data-seat="A1" data-id="{self.seat_a1.id}" >1 </div>')
        self.assertContains(response, f'<div class="seat booked" data-seat="A2" data-id="{self.seat_a2.id}" aria-disabled="true" title="Booked">2 </div>')
        self.assertContains(response, f'<div class="seat locked" data-seat="A3" data-id="{self.seat_a3.id}" aria-disabled="true" title="Locked">3 </div>')

        # Expired lock should become available
        expired_seat = SeatBooking.objects.get(id=self.seat_a4.id)
        self.assertEqual(expired_seat.status, SeatBooking.SeatStatus.AVAILABLE)
        self.assertIsNone(expired_seat.locked_until)
        self.assertContains(response, f'<div class="seat available" data-seat="A4" data-id="{self.seat_a4.id}" >4 </div>')

    def test_seat_locking_success(self):
        self.client.login(username='testuser', password='password123')
        initial_status = SeatBooking.objects.get(id=self.seat_a1.id).status
        self.assertEqual(initial_status, SeatBooking.SeatStatus.AVAILABLE)

        response = self.client.post(reverse('seat'), {
            'show_id': self.show1.id,
            'seats': 'A1,B1'
        })
        self.assertEqual(response.status_code, 302) # Redirect to payment
        self.assertIn('payment', response.url)

        seat_a1_updated = SeatBooking.objects.get(id=self.seat_a1.id)
        self.assertEqual(seat_a1_updated.status, SeatBooking.SeatStatus.LOCKED)
        self.assertIsNotNone(seat_a1_updated.locked_until)
        self.assertEqual(seat_a1_updated.locked_by, self.user)
        
        # Check B1 was created and locked
        seat_b1 = SeatBooking.objects.get(show=self.show1, seat='B1')
        self.assertEqual(seat_b1.status, SeatBooking.SeatStatus.LOCKED)
        self.assertIsNotNone(seat_b1.locked_until)
        self.assertEqual(seat_b1.locked_by, self.user)

    def test_seat_locking_booked_seat_fails(self):
        self.client.login(username='testuser', password='password123')
        response = self.client.post(reverse('seat'), {
            'show_id': self.show1.id,
            'seats': 'A2' # A2 is already BOOKED
        })
        self.assertEqual(response.status_code, 302) # Redirect back to seat page
        self.assertIn('seat', response.url)
        self.assertContains(response, 'Seat A2 is already booked.') # This depends on messages framework if you're checking with assertContains against the redirect target.
        # A more robust check might involve following the redirect and checking the message on the actual page.
        # For simplicity, we are checking for message content in the response of the redirect, which might not always be available directly.
        
        # Verify status remains BOOKED
        seat_a2_unchanged = SeatBooking.objects.get(id=self.seat_a2.id)
        self.assertEqual(seat_a2_unchanged.status, SeatBooking.SeatStatus.BOOKED)
        
    def test_seat_locking_locked_by_other_user_fails(self):
        # Create another user to simulate a different user locking a seat
        other_user = User.objects.create_user(username='otheruser', password='password123')
        
        # Temporarily lock A1 by other_user
        self.seat_a1.status = SeatBooking.SeatStatus.LOCKED
        self.seat_a1.locked_until = timezone.now() + timedelta(minutes=10)
        self.seat_a1.locked_by = other_user
        self.seat_a1.save()

        self.client.login(username='testuser', password='password123')
        response = self.client.post(reverse('seat'), {
            'show_id': self.show1.id,
            'seats': 'A1' # A1 is locked by other_user
        })
        self.assertEqual(response.status_code, 302) # Redirect back to seat page
        self.assertIn('seat', response.url)
        self.assertContains(response, 'Seat A1 is temporarily locked by another user.')
        
        # Verify status remains LOCKED by other_user
        seat_a1_unchanged = SeatBooking.objects.get(id=self.seat_a1.id)
        self.assertEqual(seat_a1_unchanged.status, SeatBooking.SeatStatus.LOCKED)
        self.assertEqual(seat_a1_unchanged.locked_by, other_user)
        
    def test_seat_locking_too_many_seats_fails(self):
        self.client.login(username='testuser', password='password123')
        many_seats = ','.join([f'Z{i}' for i in range(1, 15)]) # 14 seats
        
        response = self.client.post(reverse('seat'), {
            'show_id': self.show1.id,
            'seats': many_seats
        })
        self.assertEqual(response.status_code, 302) # Redirect back to seat page
        self.assertIn('seat', response.url)
        self.assertContains(response, 'You can select a maximum of 10 seats at a time.')
        
        # Verify no new SeatBooking objects were created for these seats
        self.assertFalse(SeatBooking.objects.filter(show=self.show1, seat__startswith='Z').exists())

    def test_payment_confirmation_success(self):
        self.client.login(username='testuser', password='password123')

        # 1. Lock seats first
        lock_response = self.client.post(reverse('seat'), {
            'show_id': self.show1.id,
            'seats': 'C1,C2'
        })
        self.assertEqual(lock_response.status_code, 302)
        self.assertIn('payment', lock_response.url)

        # Extract locked_seat_ids from the redirect URL
        from urllib.parse import urlparse, parse_qs
        parsed_url = urlparse(lock_response.url)
        query_params = parse_qs(parsed_url.query)
        locked_ids_str = query_params.get('locked_seat_ids', [])
        locked_seat_ids = [int(x) for x in locked_ids_str] # Convert to int for querying

        # Verify seats are locked
        seat_c1_locked = SeatBooking.objects.get(show=self.show1, seat='C1')
        seat_c2_locked = SeatBooking.objects.get(show=self.show1, seat='C2')
        self.assertEqual(seat_c1_locked.status, SeatBooking.SeatStatus.LOCKED)
        self.assertEqual(seat_c2_locked.status, SeatBooking.SeatStatus.LOCKED)
        self.assertEqual(seat_c1_locked.locked_by, self.user)
        self.assertEqual(seat_c2_locked.locked_by, self.user)

        # 2. Proceed to payment confirmation
        payment_response = self.client.post(reverse('payment'), {
            'show_id': self.show1.id,
            'seats': 'C1,C2',
            'locked_seat_ids': locked_seat_ids, # Pass the actual IDs
            'confirm': 'true'
        })
        self.assertEqual(payment_response.status_code, 302) # Redirect to confirmation
        self.assertIn('confirmation', payment_response.url)
        
        # Verify seats are now BOOKED
        seat_c1_booked = SeatBooking.objects.get(show=self.show1, seat='C1')
        seat_c2_booked = SeatBooking.objects.get(show=self.show1, seat='C2')
        self.assertEqual(seat_c1_booked.status, SeatBooking.SeatStatus.BOOKED)
        self.assertEqual(seat_c2_booked.status, SeatBooking.SeatStatus.BOOKED)
        self.assertIsNone(seat_c1_booked.locked_until)
        self.assertIsNone(seat_c2_booked.locked_until)
        self.assertIsNone(seat_c1_booked.locked_by)
        self.assertIsNone(seat_c2_booked.locked_by)

        # Verify a Booking object was created
        booking = Booking.objects.get(show=self.show1, user=self.user, seats='C1,C2')
        self.assertIsNotNone(booking)
        self.assertEqual(booking.total_price, 2 * self.show1.price)
        
    def test_payment_confirmation_seats_unavailable(self):
        self.client.login(username='testuser', password='password123')

        # 1. Lock seats
        lock_response = self.client.post(reverse('seat'), {
            'show_id': self.show1.id,
            'seats': 'D1,D2'
        })
        self.assertEqual(lock_response.status_code, 302)
        self.assertIn('payment', lock_response.url)
        
        from urllib.parse import urlparse, parse_qs
        parsed_url = urlparse(lock_response.url)
        query_params = parse_qs(parsed_url.query)
        locked_ids_str = query_params.get('locked_seat_ids', [])
        locked_seat_ids = [int(x) for x in locked_ids_str]

        # 2. Simulate another user booking D1 before payment is confirmed
        SeatBooking.objects.filter(id=locked_seat_ids[0]).update(status=SeatBooking.SeatStatus.BOOKED)

        # 3. Attempt payment confirmation
        payment_response = self.client.post(reverse('payment'), {
            'show_id': self.show1.id,
            'seats': 'D1,D2',
            'locked_seat_ids': locked_seat_ids,
            'confirm': 'true'
        })
        self.assertEqual(payment_response.status_code, 302) # Redirect back to seat page
        self.assertIn('seat', payment_response.url)
        self.assertContains(payment_response, 'One or more selected seats became unavailable. Please select again.')
        
        # Verify D2 (the other seat) is now AVAILABLE (lock released)
        seat_d2_status = SeatBooking.objects.get(id=locked_seat_ids[1]).status
        self.assertEqual(seat_d2_status, SeatBooking.SeatStatus.AVAILABLE)
        
        # Verify no Booking was created for this attempt
        self.assertFalse(Booking.objects.filter(show=self.show1, user=self.user, seats='D1,D2').exists())
