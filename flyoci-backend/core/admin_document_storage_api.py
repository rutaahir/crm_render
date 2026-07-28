"""Admin API for managing encrypted document folders on disk."""

from rest_framework import status
from rest_framework.views import APIView

from core.auth import StaffJWTAuthentication, StaffRolePermission
from core.document_storage import (
    list_applications_with_documents,
    purge_application_documents_from_server,
    resolve_application_by_folder_id,
    serialize_application_document_storage,
)
from core.views import api_error, api_success


class AdminApplicationDocumentsListAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "docs"

    def get(self, request):
        applications = list_applications_with_documents()
        payload = [serialize_application_document_storage(app) for app in applications]
        return api_success("Applications with documents fetched.", payload)


class AdminApplicationDocumentsDeleteAPIView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffRolePermission]
    allowed_staff_roles = ["admin"]
    required_module = "docs"

    def delete(self, request, application_id: str):
        application = resolve_application_by_folder_id(application_id)
        if not application:
            return api_error(
                "Application not found for this folder id.",
                error_code="NOT_FOUND",
                http_status=status.HTTP_404_NOT_FOUND,
            )

        if application.documents_deleted and not application.documents.exists():
            return api_success(
                "Documents were already deleted from server.",
                serialize_application_document_storage(application),
            )

        result = purge_application_documents_from_server(application)
        return api_success("Documents deleted from server.", result)
