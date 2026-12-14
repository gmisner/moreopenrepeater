"""ARC Command Hub sidecar (#543, ADR 0017/0018).

Lab-only process: terminates versioned handset signaling against mock sites.
Does not own RF/PTT; does not import the repeater core. Import handset wire
shapes only from ``contracts.arc_command_client``.
"""