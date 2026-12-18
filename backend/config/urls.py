from django.urls import include, path

urlpatterns = [
    path("api/", include("routing.urls")),
]

# Unknown URLs and crashes outside the API views answer in the API's error shape too
# (used when DEBUG is off).
handler404 = "routing.api_errors.not_found"
handler500 = "routing.api_errors.server_error"
