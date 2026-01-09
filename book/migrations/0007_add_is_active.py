# Generated manually to add soft-delete flags
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('book', '0006_seatbooking_locked_by_alter_booking_booking_id'),
    ]

    operations = [
        migrations.AddField(
            model_name='movie',
            name='is_active',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='theatre',
            name='is_active',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='show',
            name='is_active',
            field=models.BooleanField(default=True),
        ),
    ]
