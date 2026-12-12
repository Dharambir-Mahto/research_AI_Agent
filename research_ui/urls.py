from django.urls import path
from . import views
from test_series import routes as ts_routes

app_name = "research_ui"

urlpatterns = [
    path("", views.index, name="index"),
    path("test-series/", views.test_series_view, name="test_series"),
    
    # Admin Portal Views & Auth
    path("test-series/admin/login/", ts_routes.admin_login_view, name="ts_admin_login"),
    path("test-series/admin/logout/", ts_routes.admin_logout_view, name="ts_admin_logout"),
    path("test-series/admin/", ts_routes.admin_dashboard_view, name="ts_admin_dashboard"),
    path("test-series/admin/<str:section>/", ts_routes.admin_dashboard_view, name="ts_admin_section"),

    # Candidate Auth, Personal PDF Space & Personal Test Space
    path("api/candidate/me/", ts_routes.candidate_me_api, name="candidate_me"),
    path("api/candidate/signup/", ts_routes.candidate_signup_api, name="candidate_signup"),
    path("api/candidate/login/", ts_routes.candidate_login_api, name="candidate_login"),
    path("api/candidate/otp/send/", ts_routes.candidate_send_otp_api, name="candidate_send_otp"),
    path("api/candidate/otp/verify/", ts_routes.candidate_verify_otp_api, name="candidate_verify_otp"),
    path("api/candidate/gmail-auth/", ts_routes.candidate_gmail_auth_api, name="candidate_gmail_auth"),
    path("api/candidate/google-oauth/start/", ts_routes.candidate_google_oauth_start_api, name="candidate_google_oauth_start"),
    path("api/candidate/google-oauth/callback/", ts_routes.candidate_google_oauth_callback_api, name="candidate_google_oauth_callback"),
    path("api/candidate/logout/", ts_routes.candidate_logout_api, name="candidate_logout"),
    path("api/candidate/my-sessions/", ts_routes.candidate_my_sessions_api, name="candidate_my_sessions"),
    path("api/candidate/pdfs/", ts_routes.candidate_pdfs_list_api, name="candidate_pdfs_list"),
    path("api/candidate/pdfs/upload/", ts_routes.candidate_pdfs_upload_api, name="candidate_pdfs_upload"),
    path("api/candidate/pdfs/delete/", ts_routes.candidate_pdfs_delete_api, name="candidate_pdfs_delete"),
    path("api/candidate/pdfs/download/<str:filename>/", ts_routes.candidate_pdfs_download_api, name="candidate_pdfs_download"),
    path("api/candidate/pdfs/preview/<str:filename>/", ts_routes.candidate_pdfs_preview_api, name="candidate_pdfs_preview"),

    # UPSC & Multi-Exam Test Series & RAG API endpoints
    path("api/test-series/exams/", ts_routes.get_exams_api, name="ts_exams"),
    path("api/test-series/config/", ts_routes.get_config_api, name="ts_config"),
    path("api/test-series/admin/config/update/", ts_routes.update_config_api, name="ts_admin_config_update"),
    path("api/test-series/admin/courses/", ts_routes.admin_get_courses_api, name="ts_admin_courses"),
    path("api/test-series/admin/courses/update/", ts_routes.admin_update_courses_api, name="ts_admin_courses_update"),
    path("api/test-series/admin/courses/add/", ts_routes.admin_add_course_api, name="ts_admin_courses_add"),
    path("api/test-series/admin/courses/delete/", ts_routes.admin_delete_course_api, name="ts_admin_courses_delete"),
    path("api/test-series/admin/subjects/add/", ts_routes.admin_add_subject_api, name="ts_admin_subjects_add"),
    path("api/test-series/admin/subjects/delete/", ts_routes.admin_delete_subject_api, name="ts_admin_subjects_delete"),
    path("api/test-series/admin/upload-pdf/", ts_routes.upload_pdf_api, name="ts_admin_upload_pdf"),
    path("api/test-series/admin/clear-subject/", ts_routes.clear_subject_api, name="ts_admin_clear_subject"),
    path("api/test-series/admin/sessions/", ts_routes.get_admin_sessions_api, name="ts_admin_sessions"),
    path("api/test-series/admin/users/", ts_routes.admin_list_users_api, name="ts_admin_users"),
    path("api/test-series/admin/users/delete/", ts_routes.admin_delete_user_api, name="ts_admin_users_delete"),

    # Weekly Online Tests / Contests (Admin & Candidate)
    path("api/test-series/admin/weekly-contests/", ts_routes.admin_weekly_contests_list_api, name="ts_admin_weekly_contests"),
    path("api/test-series/admin/weekly-contests/create/", ts_routes.admin_weekly_contests_create_api, name="ts_admin_weekly_contests_create"),
    path("api/test-series/admin/weekly-contests/<str:contest_id>/action/", ts_routes.admin_weekly_contest_action_api, name="ts_admin_weekly_contest_action"),
    path("api/test-series/admin/weekly-contests/<str:contest_id>/leaderboard/", ts_routes.admin_weekly_contest_leaderboard_api, name="ts_admin_weekly_contest_leaderboard"),
    path("api/test-series/weekly-contests/", ts_routes.candidate_weekly_contests_api, name="ts_weekly_contests"),
    path("api/test-series/weekly-contests/<str:contest_id>/dismiss/", ts_routes.candidate_weekly_contest_dismiss_api, name="ts_weekly_contest_dismiss"),
    path("api/test-series/weekly-contests/<str:contest_id>/start/", ts_routes.candidate_weekly_contest_start_api, name="ts_weekly_contest_start"),
    path("api/test-series/weekly-contests/<str:contest_id>/submit/", ts_routes.candidate_weekly_contest_submit_api, name="ts_weekly_contest_submit"),
    path("api/test-series/weekly-contests/<str:contest_id>/leaderboard/", ts_routes.candidate_weekly_contest_leaderboard_api, name="ts_weekly_contest_leaderboard"),
    path("api/test-series/weekly-contests/<str:contest_id>/image/", ts_routes.weekly_contest_image_api, name="ts_weekly_contest_image"),

    # Advertisements & Banners (Admin & Candidate)
    path("api/test-series/admin/advertisements/", ts_routes.admin_advertisements_list_api, name="ts_admin_advertisements"),
    path("api/test-series/admin/advertisements/create/", ts_routes.admin_advertisements_create_api, name="ts_admin_advertisements_create"),
    path("api/test-series/admin/advertisements/<str:ad_id>/action/", ts_routes.admin_advertisement_action_api, name="ts_admin_advertisement_action"),
    path("api/test-series/advertisements/", ts_routes.candidate_advertisements_api, name="ts_advertisements"),
    path("api/test-series/advertisements/<str:ad_id>/image/", ts_routes.advertisement_image_api, name="ts_advertisement_image"),

    path("api/test-series/upsc/subjects/", ts_routes.get_subjects_api, name="ts_upsc_subjects"),
    path("api/test-series/mock/start/", ts_routes.start_mock_test_api, name="ts_mock_start"),
    path("api/test-series/upsc/<str:subject>/", ts_routes.get_subject_detail_api, name="ts_upsc_subject_detail"),
    path("api/test-series/upsc/<str:subject>/start/", ts_routes.start_test_api, name="ts_upsc_start"),
    path("api/test-series/session/<str:session_id>/question/<int:q_index>/", ts_routes.get_question_api, name="ts_get_question"),
    path("api/test-series/session/<str:session_id>/next-question/", ts_routes.next_question_api, name="ts_next_question"),
    path("api/test-series/session/<str:session_id>/answer/", ts_routes.record_answer_api, name="ts_record_answer"),
    path("api/test-series/session/<str:session_id>/submit/", ts_routes.submit_test_api, name="ts_submit_test"),
    path("api/test-series/session/<str:session_id>/results/", ts_routes.get_results_api, name="ts_get_results"),
    path("api/test-series/session/<str:session_id>/review/", ts_routes.get_results_api, name="ts_get_review"),
    path("api/test-series/ingest/status/", ts_routes.get_ingest_status_api, name="ts_ingest_status"),
    path("api/test-series/ingest/run/", ts_routes.trigger_ingest_api, name="ts_ingest_run"),

    path("api/chat/", views.chat_api, name="chat_api"),
    path("api/reports/", views.reports_api, name="reports_api"),
    path(
        "api/reports/download/<path:relpath>",
        views.download_report,
        name="download_report",
    ),
    path(
        "api/reports/preview/<path:relpath>",
        views.preview_report,
        name="preview_report",
    ),
    path("api/status/", views.status_api, name="status_api"),
    path("api/reset/", views.reset_api, name="reset_api"),
    path("api/conversations/", views.conversations_list_api, name="conversations_list"),
    path("api/conversations/clear/", views.conversations_clear_api, name="conversations_clear"),
    path("api/conversations/<str:conv_id>/", views.conversation_detail_api, name="conversation_detail"),
    path("api/conversations/<str:conv_id>/delete/", views.conversation_delete_api, name="conversation_delete"),
    path("api/conversations/<str:conv_id>/message/edit/", views.conversation_edit_message_api, name="conversation_edit_message"),
    path("api/upload/", views.upload_file_api, name="upload_file"),
    path("api/uploads/", views.uploads_list_api, name="uploads_list"),
    path("api/uploads/download/<path:relpath>", views.download_upload_file, name="download_upload_file"),
    path("api/uploads/preview/<path:relpath>", views.preview_upload_file, name="preview_upload_file"),
    path("favicon.ico", views.favicon_view, name="favicon"),
]
