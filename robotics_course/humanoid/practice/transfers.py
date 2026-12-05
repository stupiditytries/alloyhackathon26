"""Audit adjacent foothold transfers using the measured Warp foot-support masks."""
from itertools import groupby


def transfer_events(surfaces, contact_masks, *, fell, control_hz=50):
    """Identify ordered transfers with a sampled unsupported interval between them.

    Contact masks combine both feet. Each sample describes one controller tick.
    A landing counts only on the first touch of a new surface. The audit reports
    which surface received contact and how long it persisted.
    """
    names = [surface["id"] for surface in surfaces]
    surface_bits = {1 << i: i for i in range(len(names))}
    events = []
    tick = 1
    source_mask = 0
    touched = 0
    flight_start = None
    for mask, group in groupby(contact_masks):
        length = sum(1 for _ in group)
        if mask == 0:
            flight_start = tick
        elif flight_start is not None:
            source = surface_bits.get(source_mask)
            target = surface_bits.get(mask)
            if source is not None and target == source + 1 and not (touched & mask):
                valid_touchdown = not (fell and tick == len(contact_masks))
                # A second foot may join or leave while the target stays loaded.
                last_contact = tick - 1
                for sample_tick in range(tick, len(contact_masks) + 1):
                    if not contact_masks[sample_tick - 1] & mask or (fell and sample_tick == len(contact_masks)):
                        break
                    last_contact = sample_tick
                events.append({"from": names[source], "to": names[target],
                               "last_source_frame": flight_start - 1,
                               "unsupported_frames": tick - flight_start,
                               "unsupported_sample_time_s": (tick - flight_start) / control_hz,
                               "first_target_frame": tick, "target_support_frames": last_contact - tick + 1,
                               "valid_touchdown": valid_touchdown})
            flight_start = None
        if mask:
            source_mask = mask
            touched |= mask
        tick += length
    return events
