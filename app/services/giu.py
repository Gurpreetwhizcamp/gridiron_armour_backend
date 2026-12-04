def import_teams_for_coach(giu_email: str, giu_password: str):
    # Dummy GIU adapter. Never persist the supplied password.
    if not giu_email or not giu_password:
        raise ValueError("GIU email and password are required")
    return [{
        "external_team_id": "DEMO-TEAM-01",
        "team_name": "Demo Imported Eagles",
        "players": [
            {"external_player_id": "DEMO-P-01", "first_name": "Alex", "last_name": "Morgan", "jersey_number": "7"},
            {"external_player_id": "DEMO-P-02", "first_name": "Jordan", "last_name": "Lee", "jersey_number": "12"}
        ]
    }]
