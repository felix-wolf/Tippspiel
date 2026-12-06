from src.models.athlete import Athlete
from src.models.country import Country
from src.services.disciplines import get_discipline_services


def synchronize_start_list(event):
    services = get_discipline_services(event.event_type.discipline_id)
    return services.participant_service.get_start_list(event)


def prepare_betting(event):
    start_list = synchronize_start_list(event)
    if start_list.status == "available":
        choices = start_list.choices
    elif event.event_type.betting_on == "countries":
        choices = [{"id": country.code, "name": f"{country.flag}  {country.name}"} for country in Country.get_all()]
    else:
        gender = "f" if event.event_type.name == "women" else "m"
        choices = [
            {"id": athlete.id, "name": f"{athlete.flag}  {athlete.first_name} {athlete.last_name}"}
            for athlete in Athlete.get_all()
            if athlete.gender == gender and athlete.discipline == event.event_type.discipline_id
        ]
    return {"choices": choices, "start_list": start_list.to_dict()}
