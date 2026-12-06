"""Print the eight matched trial requests for Zak's First Footing runner."""
import json

ROUTES = {
    "RLL": ["s01_right_walkway", "s02_left_climb", "s03_left_wind"],
    "RRL": ["s01_right_walkway", "s02_right_bank_jump", "s03_left_wind"],
}


def requests():
    for friction in (0.8, 0.6):
        for seed in (0, 1):
            for choices, route_ids in ROUTES.items():
                yield {
                    "course_id": "first_footing",
                    "choices": choices,
                    "planned_route_ids": route_ids,
                    "conditions": {"friction_profile": "default_course_surface",
                                   "friction_coefficient": friction},
                    "environment_seed": seed,
                    "simulated_deadline_s": 120,
                }


if __name__ == "__main__":
    print(json.dumps(list(requests()), indent=2))
