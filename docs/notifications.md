# Notifications

Use `FlumeClient.list_notifications()` with `PersonalAuth` or `PortalAuth`:

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(PersonalAuth("email", "password", "client_id", "client_secret"))
for notification in client.list_notifications(read=False):
    print(notification.id, notification.extra)
```

The SDK follows pagination. Flume's individual notification GET endpoint
returns 404, so callers should search the collection if they need one ID.
Notification updates and deletions require `PortalAuth`:

```python
from pyflumeng import PortalAuth

portal = FlumeClient(PortalAuth("email", "password"))
portal.update_notification("notification_id", {"read": True})
```

`Notification.extra.query` contains typed query metadata when provided by the
API. Applications can submit an explicit `client.query()` request using that
window if they want additional usage samples.

## Subscription preferences

Notification subscriptions expose the server's `notification_types` bitmask.
`NotificationPreference` names the currently known flags. Preserve other bits
when changing an existing mask:

```python
from pyflumeng import NotificationPreference

subscription = portal.get_subscription("subscription_id")
if subscription is not None:
    mask = subscription.notification_types & ~int(NotificationPreference.BATTERY)
    portal.update_subscription(subscription.id, {"notification_types": mask})
```

The SDK does not automatically read, modify, or persist this bitmask as a
single operation. `update_subscription()` requires `PortalAuth`.
