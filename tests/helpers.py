from audio_switcher.models import AudioEndpoint


def ep(id, name, adapter="Realtek(R) Audio", is_input=False, form_factor=-1):
    return AudioEndpoint(
        id=id, name=name, adapter=adapter, is_input=is_input, form_factor=form_factor
    )
