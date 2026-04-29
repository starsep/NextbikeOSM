from dataclasses import dataclass


@dataclass
class MapFeatureTags:
    name: str
    extra_tags: dict[str, str]

    def _to_tags_dict(self) -> dict[str, str]:
        result = dict(name=self.name)
        result.update(self.extra_tags)
        return result

    def _key_values(self) -> list[str]:
        return [f"{key}={value}" for key, value in self._to_tags_dict().items()]

    def to_description(self) -> str:
        return "\n".join(self._key_values())

    def to_csv(self) -> str:
        return ",".join(self._key_values())
