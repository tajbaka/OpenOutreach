from django.contrib import admin

from email_bounces.models import BounceNotice, BounceScan


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BounceNotice)
class BounceNoticeAdmin(ReadOnlyAdmin):
    list_display = ("received_at", "mailbox", "kind", "reason", "campaign", "match_rule")
    list_filter = ("mailbox", "kind", "reason", "match_rule")


@admin.register(BounceScan)
class BounceScanAdmin(ReadOnlyAdmin):
    list_display = ("started_at", "mailbox", "triggered_by", "finished_at", "listed", "stored", "matched", "error")
    list_filter = ("mailbox", "triggered_by")
