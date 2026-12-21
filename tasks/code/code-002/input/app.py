from reservation import reserve

CAPACITIES = {"microscope": 4, "centrifuge": 2}


def main():
    state = []
    requests = [
        {"request_id": "r1", "resource": "microscope", "start": 0, "end": 30, "quantity": 2},
        {"request_id": "r2", "resource": "microscope", "start": 30, "end": 60, "quantity": 2},
        {"request_id": "r3", "resource": "microscope", "start": 15, "end": 45, "quantity": 2},
        {"request_id": "r2", "resource": "microscope", "start": 30, "end": 60, "quantity": 2},
        {"request_id": "r4", "resource": "centrifuge", "start": 0, "end": 45, "quantity": 1},
    ]
    for request in requests:
        try:
            record, state = reserve(state, request, CAPACITIES)
            print(f"accepted {record['request_id']} ({record['status']})")
        except ValueError as exc:
            print(f"rejected {request['request_id']}: {exc}")


if __name__ == "__main__":
    main()
