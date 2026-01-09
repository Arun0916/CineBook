from django.shortcuts import render, redirect, get_object_or_404
from .forms import SignupForm
from django.contrib.auth.models import User
# import the app's user model under a different name to avoid shadowing
from .models import user as CustomUser, movie, theatre, City, Show, Booking
from . import models as app_models
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.utils import timezone
from django.urls import reverse
from datetime import datetime, timedelta
from django.db.models import Q, ExpressionWrapper, IntegerField, Func, Value, F, CharField
import random
import string
from django.contrib import messages
from django.db.utils import OperationalError
from django.db import transaction, IntegrityError
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST
# Create your views here.
def index(request):
    search_query = request.GET.get('search_query', '')
    city_filter = request.GET.get('city_filter', '')

    all_movies = movie.objects.filter(is_active=True).distinct()

    if search_query:
        # Filter movies by title or by theatre name in associated shows
        all_movies = all_movies.filter(
            Q(title__icontains=search_query) |
            Q(show__theatre__name__icontains=search_query)
        ).distinct()
    
    if city_filter:
        all_movies = all_movies.filter(
            Q(show__theatre__city__name__iexact=city_filter)
        ).distinct()

    cities = City.objects.all().order_by('name')

    return render(request, 'index.html', {
        'movies': all_movies,
        'cities': cities,
        'search_query': search_query,
        'city_filter': city_filter,
    })


def signup_view(request):
    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():

            username = form.cleaned_data['username']
            email = form.cleaned_data['email']
            mobile = form.cleaned_data.get('mobile', '')
            password = form.cleaned_data['password']

            # user already exists check
            if User.objects.filter(username=username).exists():
                form.add_error('username', 'Username already taken')
            else:
                django_user = User(
                    username=username,
                    email=email
                )
                django_user.set_password(password)  # manual password hashing 🔐
                django_user.save()

                # Also create a record in the app's `user` table so data is visible there
                try:
                    CustomUser.objects.create(
                        username=username,
                        email=email,
                        mobile=mobile,
                        password=django_user.password
                    )
                except Exception:
                    # if the app model write fails, continue (avoid breaking UX)
                    pass

                return redirect('login')
    else:
        form = SignupForm()

    return render(request, 'signup.html', {'form': form})

def theatre(request):
    # Optionally filter by movie id
    movie_id = request.GET.get('movie')
    theatres = app_models.theatre.objects.select_related('city').filter(is_active=True)
    shows = Show.objects.filter(is_active=True).order_by('start_time')
    if movie_id:
        shows = shows.filter(movie_id=movie_id)
    return render(request, 'theatre.html', {'theatres': theatres, 'shows': shows})

def seat(request):
    # Expecting ?show_id=... for GET. On POST create a Booking and redirect to payment.
    if request.method == 'POST':
        # Require authentication before proceeding to payment/booking
        if not request.user.is_authenticated:
            return redirect(f"{reverse('login')}?next={request.get_full_path()}")

        show_id = request.POST.get('show_id')
        seats_str = request.POST.get('seats')  # comma-separated like A1,A2
        
        if not request.user.is_authenticated:
            # If not logged in, redirect to login page.
            # Next parameter will redirect back to this page after login.
            return redirect(f"{reverse('login')}?next={request.get_full_path()}")

        user_obj = request.user

        try:
            show = Show.objects.get(id=show_id)
        except Show.DoesNotExist:
            messages.error(request, 'Invalid show selected.')
            return redirect('index')

        seats_list = [s.strip() for s in seats_str.split(',') if s and s.strip()]
        
        # Prevent selection of more than 10 seats at once
        if len(seats_list) > 10:
            messages.error(request, 'You can select a maximum of 10 seats at a time.')
            return redirect(reverse('seat') + f'?show_id={show.id}')
        
        if not seats_list:
            messages.error(request, 'Please select at least one seat.')
            return redirect(reverse('seat') + f'?show_id={show.id}')

        locked_seat_ids = []
        try:
            with transaction.atomic():
                # Lock selected seats
                # For each seat code in seats_list, try to find an existing SeatBooking
                # that is available or has an expired lock.
                # If not found, create a new SeatBooking.
                # If found and available, lock it.
                # If found and locked but expired, re-lock it.
                # If found and booked or currently locked (not expired), raise an error.
                now = timezone.now()
                for s_code in seats_list:
                    seat_booking, created = app_models.SeatBooking.objects.select_for_update().get_or_create(
                    show=show,
                        seat=s_code,
                        defaults={
                            'status': app_models.SeatBooking.SeatStatus.LOCKED,
                            'locked_until': now + timedelta(minutes=10),
                            'booking': None, # Ensure it's not tied to a past booking if re-locking
                            'locked_by': user_obj
                        }
                    )

                    if not created:
                        if seat_booking.status == app_models.SeatBooking.SeatStatus.BOOKED:
                            raise IntegrityError(f'Seat {s_code} is already booked.')
                        elif seat_booking.status == app_models.SeatBooking.SeatStatus.LOCKED and seat_booking.locked_until > now:
                            raise IntegrityError(f'Seat {s_code} is temporarily locked by another user.')
                        else: # Available or expired lock, so we can lock it
                            seat_booking.status = app_models.SeatBooking.SeatStatus.LOCKED
                            seat_booking.locked_until = now + timedelta(minutes=10)
                            seat_booking.locked_by = user_obj
                            seat_booking.save()
                    
                    locked_seat_ids.append(str(seat_booking.id))
        
        except IntegrityError as e:
            messages.error(request, str(e))
            return redirect(reverse('seat') + f'?show_id={show.id}')
        except Exception as e:
            messages.error(request, f'An unexpected error occurred: {e}')
            return redirect(reverse('seat') + f'?show_id={show.id}')
        
        # Redirect to payment with selected seats and locked seat IDs
        url = reverse('payment') + f'?show_id={show.id}&seats={seats_str}'
        for seat_id in locked_seat_ids:
            url += f'&locked_seat_ids={seat_id}'
        return redirect(url)

    # GET request: Display available seats
    show_id = request.GET.get('show_id')
    show = None
    all_seats = []
    
    if show_id:
        try:
            show = Show.objects.get(id=show_id)
            now = timezone.now()
            
            # Release any expired locks
            expired_locks = app_models.SeatBooking.objects.filter(
                show=show,
                status=app_models.SeatBooking.SeatStatus.LOCKED,
                locked_until__lt=now
            )
            for seat_booking in expired_locks:
                seat_booking.status = app_models.SeatBooking.SeatStatus.AVAILABLE
                seat_booking.locked_until = None
                seat_booking.booking = None # Clear booking reference as well
                seat_booking.locked_by = None
                seat_booking.save()

            # Fetch all seats for the show
            all_seats_qs = app_models.SeatBooking.objects.filter(show=show).order_by('seat')

            # If no seats exist for this show, create a default set
            if not all_seats_qs.exists():
                rows = ["A","B","C","D","E","F","G","H"]
                seats_per_row = 12
                new_seats = []
                for r in rows:
                    for i in range(1, seats_per_row + 1):
                        seat_code = f"{r}{i}"
                        new_seats.append(app_models.SeatBooking(
                            show=show,
                            seat=seat_code,
                            status=app_models.SeatBooking.SeatStatus.AVAILABLE
                        ))
                app_models.SeatBooking.objects.bulk_create(new_seats)
                all_seats_qs = app_models.SeatBooking.objects.filter(show=show).order_by('seat')

            # Build rows grouped by first letter and sort seats numerically within each row
            rows_map = {}
            for seat_booking in all_seats_qs:
                row_letter = seat_booking.seat[:1]
                seat_number_str = seat_booking.seat[1:]
                try:
                    seat_num = int(seat_number_str)
                except ValueError:
                    seat_num = seat_number_str
                # attach display_number for template
                seat_booking.display_number = seat_num
                rows_map.setdefault(row_letter, []).append((seat_num, seat_booking))

            seats_by_row = []
            for row_letter in sorted(rows_map.keys()):
                items = rows_map[row_letter]
                # sort by numeric seat number (or string if unparsable)
                items.sort(key=lambda t: (isinstance(t[0], int) and t[0]) or int(str(t[0])) if str(t[0]).isdigit() else str(t[0]))
                seats = [t[1] for t in items]
                seats_by_row.append({'grouper': row_letter, 'list': seats})

        except Show.DoesNotExist:
            show = None
            messages.error(request, 'Invalid show selected.')
            return redirect('index')
            

    return render(request, 'seat.html', {
        'show': show,
        'seats_by_row': seats_by_row,
        'SeatStatus': app_models.SeatBooking.SeatStatus
    })


def payment(request):
    # This view handles both the display of payment summary (GET or first POST from seat selection)
    # and the final confirmation of booking (second POST with 'confirm').
    if request.method == 'POST':
        show_id = request.POST.get('show_id')
        seats_str = request.POST.get('seats') # comma-separated A1,A2
        locked_seat_ids = request.POST.getlist('locked_seat_ids') # list of SeatBooking IDs for locked seats

        # If user confirmed payment, finalize booking
        if request.POST.get('confirm'):
            user_obj = request.user if request.user.is_authenticated else None
            print(f"[PAYMENT CONFIRM] User: {user_obj.username if user_obj else 'Anonymous'}, Show ID: {show_id}, Seats Str: {seats_str}, Locked Seat IDs: {locked_seat_ids}")

            try:
                show = Show.objects.get(id=show_id)
            except Show.DoesNotExist:
                messages.error(request, 'Invalid show selected.')
                return redirect('index')

            # Ensure seat_list is generated from the original seats_str for consistency
            seats_list = [s.strip() for s in seats_str.split(',') if s and s.strip()]

            try:
                with transaction.atomic():
                    # Re-acquire locks and verify status for selected seats
                    locked_seat_bookings = app_models.SeatBooking.objects.filter(
                        id__in=locked_seat_ids,
                        show=show,
                        status=app_models.SeatBooking.SeatStatus.LOCKED,
                        locked_until__gt=timezone.now(),
                        locked_by=user_obj
                    ).select_for_update()

                    print(f"[PAYMENT CONFIRM] Expected seats to book: {len(seats_list)}, Actually locked: {len(locked_seat_bookings)}")
                    for sb in locked_seat_bookings:
                        print(f"[PAYMENT CONFIRM] Processing seat {sb.seat} (ID: {sb.id}), current status: {sb.status}, locked_until: {sb.locked_until}, locked_by: {sb.locked_by}")

                    if len(locked_seat_bookings) != len(seats_list):
                        # Some seats were unlocked or double-booked between requests
                        messages.error(request, 'One or more selected seats became unavailable. Please select again.')
                        # Release any locks we still hold
                        for sb in locked_seat_bookings:
                            sb.status = app_models.SeatBooking.SeatStatus.AVAILABLE
                            sb.locked_until = None
                            sb.save()
                        return redirect(reverse('seat') + f'?show_id={show.id}')

                    # All good, proceed with final booking
                    total = len(seats_list) * float(show.price)
                    bid = ''.join(random.choices(string.ascii_uppercase + string.digits, k=10))

                    booking = Booking.objects.create(
                        booking_id=bid,
                        show=show,
                        user=user_obj,
                        seats=seats_str,
                        total_price=total,
                    )
                    for sb in locked_seat_bookings:
                        sb.booking = booking
                        sb.status = app_models.SeatBooking.SeatStatus.BOOKED
                        sb.locked_until = None # Clear locked_until once booked
                        sb.save()
                
                url = f"{reverse('confirmation')}?booking_id={booking.booking_id}"
                return redirect(url)
            except IntegrityError as e:
                messages.error(request, str(e))
                return redirect(reverse('seat') + f'?show_id={show.id}')
            except Exception as e:
                messages.error(request, f'An unexpected error occurred during payment confirmation: {e}')
                return redirect(reverse('seat') + f'?show_id={show.id}')

        # Otherwise render payment summary page (first POST from seat selection)
        try:
            show = Show.objects.get(id=show_id)
        except Show.DoesNotExist:
            show = None
            messages.error(request, 'Invalid show selected.')
            return redirect('index')

        seat_count = len([s for s in seats_str.split(',') if s.strip()]) if seats_str else 0
        total = seat_count * float(show.price) if show else 0

        # Pass locked_seat_ids to the payment template so they can be sent back on confirm
        return render(request, 'payment.html', {
            'show': show,
            'seats': seats_str,
            'seat_count': seat_count,
            'total': total,
            'locked_seat_ids': locked_seat_ids # pass this to the template
        })

    return redirect('index')

def confirmation(request):
    booking_id = request.GET.get('booking_id')
    booking = None
    if booking_id:
        try:
            booking = Booking.objects.get(booking_id=booking_id)
        except Booking.DoesNotExist:
            booking = None

    return render(request, 'confirmation.html', {'booking': booking})


def download_ticket(request, booking_id=None):
    # Prefer generating a PDF ticket using reportlab if available; otherwise fall back to a text file.
    if not booking_id:
        return redirect('index')

    try:
        booking = Booking.objects.select_related('show__movie', 'show__theatre').get(booking_id=booking_id)
    except Booking.DoesNotExist:
        return redirect('index')

    # Try to import reportlab on demand to avoid hard dependency failures
    try:
        from io import BytesIO
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas
        has_pdf = True
    except Exception:
        has_pdf = False

    if has_pdf:
        buffer = BytesIO()
        width, height = A4
        c = canvas.Canvas(buffer, pagesize=A4)
        margin = 20 * mm
        x = margin
        y = height - margin

        c.setFont('Helvetica-Bold', 18)
        c.drawString(x, y, 'CINEBOOK - Ticket')
        y -= 12 * mm

        c.setFont('Helvetica', 11)
        lines = [
            ('Booking ID:', booking.booking_id),
            ('Movie:', booking.show.movie.title),
            ('Language / Duration:', f"{booking.show.movie.language} • {booking.show.movie.duration}"),
            ('Theatre:', booking.show.theatre.name),
            ('Address:', booking.show.theatre.address or ''),
            ('Show Time:', booking.show.start_time.strftime('%Y-%m-%d %H:%M')),
            ('Seats:', booking.seats),
            ('Total Paid:', f'₹{booking.total_price}'),
        ]

        for label, val in lines:
            c.setFont('Helvetica-Bold', 10)
            c.drawString(x, y, label)
            c.setFont('Helvetica', 10)
            c.drawString(x + 40 * mm, y, str(val))
            y -= 8 * mm

        y -= 6 * mm
        c.setFont('Helvetica-Oblique', 9)
        c.drawString(x, y, 'Thank you for booking with CineBook!')

        c.showPage()
        c.save()
        pdf = buffer.getvalue()
        buffer.close()

        response = HttpResponse(pdf, content_type='application/pdf')
        filename = f"ticket_{booking.booking_id}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    # Fallback: plain text ticket
    lines = []
    lines.append('CINEBOOK - Ticket')
    lines.append('Booking ID: ' + booking.booking_id)
    lines.append('Movie: ' + booking.show.movie.title)
    lines.append('Theatre: ' + booking.show.theatre.name)
    lines.append('Address: ' + (booking.show.theatre.address or ''))
    lines.append('Show Time: ' + booking.show.start_time.strftime('%Y-%m-%d %H:%M'))
    lines.append('Seats: ' + booking.seats)
    lines.append('Total Paid: ₹' + str(booking.total_price))
    lines.append('\nThank you for booking with CineBook!')

    content = '\n'.join(lines)
    response = HttpResponse(content, content_type='text/plain; charset=utf-8')
    filename = f"ticket_{booking.booking_id}.txt"
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@require_POST
def lock_seats(request):
    # AJAX endpoint to lock seats temporarily for the current user/session
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    show_id = request.POST.get('show_id')
    seats_str = request.POST.get('seats', '')
    seats_list = [s.strip() for s in seats_str.split(',') if s and s.strip()]
    if not seats_list or not show_id:
        return JsonResponse({'error': 'show_id and seats required'}, status=400)

    try:
        show = Show.objects.get(id=show_id)
    except Show.DoesNotExist:
        return JsonResponse({'error': 'Invalid show'}, status=400)

    now = timezone.now()
    locked = []
    failed = []
    try:
        with transaction.atomic():
            for s_code in seats_list:
                seat_booking, created = app_models.SeatBooking.objects.select_for_update().get_or_create(
                    show=show,
                    seat=s_code,
                    defaults={
                        'status': app_models.SeatBooking.SeatStatus.LOCKED,
                            'locked_until': now + timedelta(minutes=10),
                            'booking': None,
                            'locked_by': request.user
                    }
                )

                if not created:
                    if seat_booking.status == app_models.SeatBooking.SeatStatus.BOOKED:
                        failed.append({'seat': s_code, 'reason': 'booked'})
                        continue
                    if seat_booking.status == app_models.SeatBooking.SeatStatus.LOCKED and seat_booking.locked_until > now:
                        # If it's locked but by the same user, refresh the lock and succeed
                        if seat_booking.locked_by_id == request.user.id:
                            seat_booking.locked_until = now + timedelta(minutes=10)
                            seat_booking.save()
                        else:
                            failed.append({'seat': s_code, 'reason': 'locked'})
                            continue
                    else:
                        # available or expired lock
                        seat_booking.status = app_models.SeatBooking.SeatStatus.LOCKED
                        seat_booking.locked_until = now + timedelta(minutes=10)
                        seat_booking.locked_by = request.user
                        seat_booking.save()

                locked.append({'seat': seat_booking.seat, 'id': seat_booking.id})

        return JsonResponse({'locked': locked, 'failed': failed})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@require_POST
def unlock_seats(request):
    # AJAX endpoint to release locks for given SeatBooking IDs
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    ids = request.POST.getlist('locked_seat_ids') or request.POST.get('locked_seat_ids', '')
    if isinstance(ids, str):
        ids = [i.strip() for i in ids.split(',') if i.strip()]

    if not ids:
        return JsonResponse({'unlocked': []})

    unlocked = []
    try:
        with transaction.atomic():
            now = timezone.now()
            q = app_models.SeatBooking.objects.filter(id__in=ids)
            for sb in q:
                # Only clear locks that belong to the requesting user
                if sb.status == app_models.SeatBooking.SeatStatus.LOCKED and sb.locked_by_id == request.user.id:
                    sb.status = app_models.SeatBooking.SeatStatus.AVAILABLE
                    sb.locked_until = None
                    sb.booking = None
                    sb.locked_by = None
                    sb.save()
                    unlocked.append(sb.id)
        return JsonResponse({'unlocked': unlocked})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)



def login(request):
    if request.method == 'POST':
        identifier = request.POST.get('username') or request.POST.get('email') or ''
        password = request.POST.get('password')

        # Try authenticate assuming identifier is username
        user = authenticate(request, username=identifier, password=password)

        # If that fails and identifier looks like an email, try resolving to a username
        if user is None and '@' in identifier:
            try:
                django_user = User.objects.get(email=identifier)
                user = authenticate(request, username=django_user.username, password=password)
            except User.DoesNotExist:
                user = None

        if user is not None:
            auth_login(request, user)
            return redirect('index')
        else:
            return render(request, 'login.html', {'error': 'Invalid credentials', 'username': identifier})

    return render(request, 'login.html')
def admin_login(request):
    # Default admin credentials (use only for local/dev convenience)
    DEFAULT_ADMIN_USERNAME = 'admin'
    DEFAULT_ADMIN_PASSWORD = 'admin@1234'
    DEFAULT_ADMIN_EMAIL = 'admin@example.com'

    if request.method == 'POST':
        identifier = request.POST.get('username') or request.POST.get('email') or ''
        password = request.POST.get('password')

        # If user submitted the default credentials, ensure a superuser exists and log them in
        if identifier == DEFAULT_ADMIN_USERNAME and password == DEFAULT_ADMIN_PASSWORD:
            try:
                admin_user = User.objects.get(username=DEFAULT_ADMIN_USERNAME)
                # ensure flags and password are correct for admin access
                admin_user.is_staff = True
                admin_user.is_superuser = True
                admin_user.set_password(DEFAULT_ADMIN_PASSWORD)
                admin_user.email = DEFAULT_ADMIN_EMAIL
                admin_user.save()
            except User.DoesNotExist:
                admin_user = User.objects.create_superuser(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_PASSWORD)

            auth_login(request, admin_user)
            messages.success(request, 'Welcome Admin!')
            return redirect('admin_dashboard')

        # Try authenticate assuming identifier is username
        user = authenticate(request, username=identifier, password=password)

        # If that fails and identifier looks like an email, resolve to username
        if user is None and '@' in identifier:
            try:
                django_user = User.objects.get(email=identifier)
                user = authenticate(request, username=django_user.username, password=password)
            except User.DoesNotExist:
                user = None

        # Only allow staff/superuser to access admin dashboard
        if user is not None and (user.is_staff or user.is_superuser):
            auth_login(request, user)
            messages.success(request, "Welcome Admin!")
            return redirect('admin_dashboard')
        else:
            return render(request, 'admin_login.html', {'error': 'Invalid admin credentials', 'username': identifier})

    return render(request, 'admin_login.html')
    

def logout_view(request):
    """Log the user out and redirect to the homepage."""
    try:
        auth_logout(request)
    except Exception:
        pass
    return redirect('index')

def admin_dashboard(request):
    # Restrict access to staff or superuser
    if not request.user.is_authenticated or not (request.user.is_staff or request.user.is_superuser):
        return redirect('admin_login')
    # Handle POST actions for adding movie/theatre/show
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'add_movie':
                title = request.POST.get('title')
                language = request.POST.get('language')
                duration = request.POST.get('duration')
                image = request.FILES.get('image')
                if title:
                    # include image if provided
                    if image:
                        app_models.movie.objects.create(title=title, language=language or '', duration=duration or '', image=image)
                    else:
                        app_models.movie.objects.create(title=title, language=language or '', duration=duration or '')
                    messages.success(request, 'Movie added')
                else:
                    messages.error(request, 'Movie title required')

            elif action == 'add_theatre':
                name = request.POST.get('name')
                city_name = request.POST.get('city')
                address = request.POST.get('address')
                if name and city_name:
                    city_obj, _ = app_models.City.objects.get_or_create(name=city_name)
                    app_models.theatre.objects.create(name=name, city=city_obj, address=address or '')
                    messages.success(request, 'Theatre added')
                else:
                    messages.error(request, 'Theatre name and city required')

            elif action == 'add_show':
                movie_id = request.POST.get('movie_id')
                theatre_id = request.POST.get('theatre_id')
                start_time = request.POST.get('start_time')
                price = request.POST.get('price')
                if movie_id and theatre_id and start_time:
                    # parse datetime (expects ISO-ish from datetime-local)
                    from django.utils.dateparse import parse_datetime
                    dt = parse_datetime(start_time)
                    if dt is None:
                        messages.error(request, 'Invalid start time format')
                    else:
                        mv = app_models.movie.objects.get(id=movie_id)
                        th = app_models.theatre.objects.get(id=theatre_id)
                        Show.objects.create(movie=mv, theatre=th, start_time=dt, price=price or 0)
                        messages.success(request, 'Show added')
                else:
                    messages.error(request, 'Movie, theatre and start time required')

            elif action == 'delete_movie':
                movie_id = request.POST.get('movie_id')
                if movie_id:
                    try:
                        mv = app_models.movie.objects.get(id=movie_id)
                        mv.is_active = False
                        mv.save()
                        # deactivate related shows
                        Show.objects.filter(movie=mv).update(is_active=False)
                        messages.success(request, 'Movie deactivated (soft-deleted)')
                    except app_models.movie.DoesNotExist:
                        messages.error(request, 'Movie not found')
                    except Exception as e:
                        messages.error(request, f'Could not deactivate movie: {e}')
                else:
                    messages.error(request, 'Movie id required for deletion')

            elif action == 'delete_theatre':
                theatre_id = request.POST.get('theatre_id')
                if theatre_id:
                    try:
                        th = app_models.theatre.objects.get(id=theatre_id)
                        th.is_active = False
                        th.save()
                        # deactivate related shows
                        Show.objects.filter(theatre=th).update(is_active=False)
                        messages.success(request, 'Theatre deactivated (soft-deleted)')
                    except app_models.theatre.DoesNotExist:
                        messages.error(request, 'Theatre not found')
                    except Exception as e:
                        messages.error(request, f'Could not deactivate theatre: {e}')
                else:
                    messages.error(request, 'Theatre id required for deletion')

            elif action == 'delete_show':
                show_id = request.POST.get('show_id')
                if show_id:
                    try:
                        sh = Show.objects.get(id=show_id)
                        sh.is_active = False
                        sh.save()
                        messages.success(request, 'Show deactivated (soft-deleted)')
                    except Show.DoesNotExist:
                        messages.error(request, 'Show not found')
                    except Exception as e:
                        messages.error(request, f'Could not deactivate show: {e}')
                else:
                    messages.error(request, 'Show id required for deletion')

        except Exception as e:
            messages.error(request, f'Error: {e}')

        return redirect('admin_dashboard')

    try:
        movies_count = app_models.movie.objects.filter(is_active=True).count()
        theatres_count = app_models.theatre.objects.filter(is_active=True).count()
        shows_count = Show.objects.filter(is_active=True).count()
        bookings_count = Booking.objects.count()

        recent_bookings = list(Booking.objects.select_related('show').order_by('-id')[:10])

        movies_list = list(app_models.movie.objects.all())
        theatres_list = list(app_models.theatre.objects.all())
        shows_list = list(Show.objects.all().order_by('-start_time')[:50])

    except OperationalError:
        # Likely migrations not applied yet (missing `image` column). Show helpful message and avoid crash.
        messages.error(request, 'Database schema out of date — please run migrations (see instructions).')
        movies_count = theatres_count = shows_count = bookings_count = 0
        recent_bookings = []
        movies_list = []
        theatres_list = []
        shows_list = []

    return render(request, 'admin_dashboard.html', {
        'movies_count': movies_count,
        'theatres_count': theatres_count,
        'shows_count': shows_count,
        'bookings_count': bookings_count,
        'recent_bookings': recent_bookings,
        'movies_list': movies_list,
        'theatres_list': theatres_list,
        'shows_list': shows_list,
    })



