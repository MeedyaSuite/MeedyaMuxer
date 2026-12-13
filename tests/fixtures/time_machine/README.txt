Time Machine fixtures (build 84, #537).
Measured on a real Mac with read-only commands, then names and IDs replaced with test values (trimmed to the keys the app reads):
  destinationinfo_local.plist (shape), status_idle.plist, diskutil_apfs_volume.plist, diskutil_apfs_backup_volume.plist,
  diskutil_apfs_store.plist, diskutil_internal.plist.
NOT captured (written by hand from the documented shape): destinationinfo_network, _two, _not_mounted, _none, _not_a_plist,
  status_running_NOT_CAPTURED.plist (the keys while a backup runs are not yet measured),
  diskutil_internal_store, diskutil_hfs_external, diskutil_disk_image.
