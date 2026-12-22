# Notifications

Use `FlumeClient.list_notifications()` with either `PersonalAuth` or `PortalAuth`:

```python
from pyflumeng import FlumeClient, PersonalAuth

auth = PersonalAuth("email", "password", "client_id", "client_secret")
client = FlumeClient(auth)
notifications = client.list_notifications(read=False)
```

Portal history defaults to all notifications in descending creation order.
Personal accounts retain unread-first filtering and ascending order.
Use `read=False` to request only unread alerts. The client follows every page. Use `iter_pages()` if you need page-by-page processing. `get_notification(id)` searches the collection because Flume's individual GET notification endpoint does not work. Notification mutations require Portal authentication.

The Personal API can return a string in `Subscription.alert_info`. The
portal can return a `SubscriptionAlertInfo` object. Check the type before
reading `.info`. Historical alerts store the list of device IDs in
`alert.query.device_id` when a query is present.

## Notification preferences

Portal notification subscriptions store their enabled categories in one integer
bitmask. `NotificationPreference` uses the [Personal API names](https://flumetech.readme.io/docs/notification-constants)
for Usage Alert (`1`), Budget (`2`), General (`4`), Heartbeat (`8`), and
Battery (`16`). The portal also uses Device Moved (`32`). A live subscription used mask `127`,
which includes an additional currently unnamed bit `64`. PyFlumeNG therefore
never reconstructs the whole mask from the known enum.

```python
from pyflumeng import FlumeClient, NotificationPreference, PortalAuth

portal_client = FlumeClient(PortalAuth("email", "password"))
subscription = portal_client.list_notification_subscriptions()[0]
print(subscription.unknown_notification_bits)  # preserves e.g. 64

portal_client.set_subscription_notification_preference(
    subscription.id,
    NotificationPreference.BATTERY,
    False,
)
```

`set_subscription_notification_preference()` first reads the current mask,
changes only the selected known bit, and PATCHes the resulting integer. Unknown
bits remain untouched. Subscription mutations require `PortalAuth`.

Use `set_email_preference(location_id, preference, enabled)` to manage
location email alerts. Enabling the first creates the email subscription with
General included. Clearing the last bit deletes it. Emergency contacts are excluded.

## Usage-alert notification detail

When the notification has no device ID, the client uses the single device ID
in `extra.query.device_id`. If the list is empty or ambiguous, the client
returns `None` without querying a device.

Usage-alert notifications may contain `extra.query` with `bucket`,
`since_datetime`, `until_datetime`, and `tz`. The portal re-runs that window
through the device query endpoint with `operation="AVG"` and
`units="GALLONS"`. PyFlumeNG exposes the same behavior:

```python
notification = client.get_notification("notification_id")
if notification is not None:
    detail = client.get_notification_usage_detail(notification)
    if detail is not None:
        print(detail.average_gpm, detail.duration_minutes)
```

`build_notification_usage_query()` exposes the exact query payload without
sending it. `get_notification_usage_detail()` returns a typed
`NotificationUsageDetail`; sparse budget/general notifications with no usable
query return `None` rather than inventing values.

`detail.average` and `detail.samples` use the requested units and bucket.
For minute buckets, `detail.average_gpm` converts gallons, liters, cubic feet,
or cubic meters to US gallons per minute. It returns `None` for other buckets,
unrecognized units, or missing measurements.

All exact signatures and return types are generated in the
[API reference](api-reference.md).

## Smart leak alerts

Use the event linked to the notification even if the device has a different
active leak now. The graph uses the supplied bucket and multiplier. A missing
chart returns an empty list. Ordinary alert averages remain separate.

```python
leak = portal_client.get_notification_leak(notification)
if leak is not None:
    print(leak.active, leak.duration, leak.total_gpm, leak.total_gallons)
    samples = portal_client.get_leak_usage(leak)
```

For the dashboard, use `get_active_leak(device_id)` to resolve current status
to an event. `get_leak(device_id)` still returns the status itself. An ongoing
event needs an offset-aware start time to calculate elapsed time reliably.
