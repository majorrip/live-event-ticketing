"""Rules that must hold whatever code (or person with psql) touches the tables."""

from django.db import migrations

UP = """
CREATE FUNCTION booking_transition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (
        ('HELD', 'PAID'), ('HELD', 'EXPIRED'), ('HELD', 'RELEASED'),
        ('EXPIRED', 'PAID'), ('PAID', 'CANCELLED')
    ) THEN
        RAISE EXCEPTION 'illegal booking transition % -> %', OLD.status, NEW.status
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER booking_transition BEFORE UPDATE OF status ON ticketing_booking
    FOR EACH ROW EXECUTE FUNCTION booking_transition();

CREATE FUNCTION keep_forever() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% keeps every row', TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
END $$;
CREATE TRIGGER keep_webhook_events BEFORE DELETE ON ticketing_webhookevent
    FOR EACH ROW EXECUTE FUNCTION keep_forever();
CREATE TRIGGER keep_webhook_deliveries BEFORE UPDATE OR DELETE ON ticketing_webhookdelivery
    FOR EACH ROW EXECUTE FUNCTION keep_forever();
"""
DOWN = """
DROP TRIGGER keep_webhook_deliveries ON ticketing_webhookdelivery;
DROP TRIGGER keep_webhook_events ON ticketing_webhookevent;
DROP FUNCTION keep_forever;
DROP TRIGGER booking_transition ON ticketing_booking;
DROP FUNCTION booking_transition;
"""


class Migration(migrations.Migration):
    dependencies = [("ticketing", "0001_initial")]
    operations = [migrations.RunSQL(UP, DOWN)]
