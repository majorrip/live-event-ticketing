from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import BasePermission

from ..models import User


class SessionAuth(SessionAuthentication):
    """Django session cookie plus CSRF token. The header makes "not signed in" a 401, not 403."""

    def authenticate_header(self, request) -> str:
        return "Session"


class _Role(BasePermission):
    role = ""
    message = ""

    def has_permission(self, request, view) -> bool:
        if not request.user or not request.user.is_authenticated:
            raise NotAuthenticated
        return request.user.role == self.role


class IsCustomer(_Role):
    role = User.Role.CUSTOMER
    message = "Only customers can do this."


class IsOrganizer(_Role):
    role = User.Role.ORGANIZER
    message = "Only organizers can do this."
