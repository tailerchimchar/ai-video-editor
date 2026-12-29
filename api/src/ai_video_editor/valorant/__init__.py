"""Valorant game understanding and Shorts: rounds, ranking, overlays, audio."""


def is_valorant(game: str | None) -> bool:
    """True for any spelling of the game, including Outplayed session folder names."""
    from ..profiles import load_profile

    if not game:
        return False
    return "valorant" in game.lower() or load_profile(game).meta.game == "valorant"
