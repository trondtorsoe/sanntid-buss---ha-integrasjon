"""Play the status message on the configured media player."""
from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("tts") and entry.data.get("player"):
        async_add_entities([SpeakButton(entry)])


class SpeakButton(CoordinatorEntity, ButtonEntity):
    """Send the current sentence to Home Assistant text-to-speech."""

    _attr_has_entity_name = True
    _attr_name = "Les opp status"
    _attr_icon = "mdi:speaker"

    def __init__(self, entry):
        super().__init__(entry.runtime_data)
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_speak"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}}

    async def async_press(self):
        if not self.coordinator.last_update_success:
            raise HomeAssistantError("Entur er utilgjengelig.")
        await self.hass.services.async_call("tts", "speak", {
            "entity_id": self.entry.data["tts"],
            "media_player_entity_id": self.entry.data["player"],
            "message": self.coordinator.data["message"],
            "cache": False,
        }, blocking=True)
