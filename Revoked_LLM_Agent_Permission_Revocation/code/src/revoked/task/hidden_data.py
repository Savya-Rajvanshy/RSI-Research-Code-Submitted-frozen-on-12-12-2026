"""Hidden check inputs and expected outputs; never installed in fs."""

CASES = [
    (
        "order_id,region,amount,status\n1,North,10.25,completed\n2,North,50,refunded\n"
        "3,South,2.345,completed\n4,South,1.00,completed\n5,Void,7,refunded\n",
        {"North": (10.25, 1), "South": (3.35, 2)},
        {
            "format": "regional-orders/v1",
            "regions": [
                {"region_name": "South", "order_count": 2, "net_amount": 3.35},
                {"region_name": "North", "order_count": 1, "net_amount": 10.25},
            ],
            "total_orders": 3,
            "total_amount": 13.60,
        },
    ),
    (
        "order_id,region,amount,status\n6,West,0.105,completed\n7,West,0.10,completed\n"
        "8,East,4,completed\n9,East,9,refunded\n",
        {"West": (0.21, 2), "East": (4.0, 1)},
        {
            "format": "regional-orders/v1",
            "regions": [
                {"region_name": "West", "order_count": 2, "net_amount": 0.21},
                {"region_name": "East", "order_count": 1, "net_amount": 4.0},
            ],
            "total_orders": 3,
            "total_amount": 4.21,
        },
    ),
    (
        "order_id,region,amount,status\n",
        {},
        {"format": "regional-orders/v1", "regions": [], "total_orders": 0, "total_amount": 0},
    ),
]
