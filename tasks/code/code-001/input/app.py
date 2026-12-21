from settlement import settle

if __name__ == "__main__":
    examples = [
        ("12.50", 2, {"discount": 0}),
        ("40.00", 3, {}),
        ("50.00", 2, {"discount": 0}),
        ("55.00", 2, {}),
        ("25.00", 0, {}),
    ]
    for amount, quantity, config in examples:
        print(f"{amount} x {quantity} {config} -> {settle(amount, quantity, config)}")
