from django.urls import include, path

from ticketing.api import reports, views

api = [
    path("session", views.SessionView.as_view()),
    path("events", views.EventsView.as_view()),
    path("events/<int:event_id>/map", views.SeatMapView.as_view()),
    path("events/<int:event_id>/changes", views.SeatChangesView.as_view()),
    path("events/<int:event_id>/quote", views.QuoteView.as_view()),
    path("events/<int:event_id>/suggest", views.SuggestView.as_view()),
    path("holds", views.HoldsView.as_view()),
    path("bookings", views.BookingsView.as_view()),
    path("bookings/<uuid:booking_id>", views.BookingView.as_view()),
    path("bookings/<uuid:booking_id>/release", views.ReleaseView.as_view()),
    path("bookings/<uuid:booking_id>/coupon", views.CouponView.as_view()),
    path("bookings/<uuid:booking_id>/pay", views.PayView.as_view()),
    path("bookings/<uuid:booking_id>/cancel", views.CancelView.as_view()),
    path("organizer/events", reports.EventsView.as_view()),
    path("organizer/event-defaults", reports.DefaultsView.as_view()),
    path("organizer/events/<int:event_id>/listed", reports.ListedView.as_view()),
    path("organizer/events/<int:event_id>/daily", reports.DailyView.as_view()),
    path("organizer/events/<int:event_id>/sections", reports.SectionsView.as_view()),
    path("organizer/events/<int:event_id>/bookings", reports.BookingListView.as_view()),
    path("organizer/events/<int:event_id>/attention", reports.AttentionView.as_view()),
    path("organizer/payments/<int:payment_id>/refunded", reports.RefundedView.as_view()),
]

urlpatterns = [
    path("api/", include(api)),
    path("holds", views.HoldsView.as_view()),  # the exact path named in the brief
    path("webhooks/payment", views.payment_webhook),
    path("gateway/", include("gateway.urls")),
]
