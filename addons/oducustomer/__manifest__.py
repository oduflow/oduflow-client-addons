{
    "name": "OduCustomer",
    "author": "Oduflow",
    "summary": "Email audiences, campaigns and asynchronous delivery",
    "version": "20.0.1.63.0",
    "license": "LGPL-3",
    "depends": ["mail", "bus", "base_import"],
    "data": ["security/groups.xml", "security/ir.access.csv", "data/oducustomer.query.field.csv", "views/customer.xml", "views/signup.xml", "views/collection.xml", "views/broadcast.xml",
             "views/broadcast_audience.xml", "views/broadcast_goal.xml", "views/broadcast_volume.xml", "views/broadcast_ab.xml", "views/frequency.xml", "views/transactional.xml",
             "views/smart_segment.xml", "views/design_studio.xml"],
    "assets": {
        "web.assets_backend": [
            "oducustomer/static/src/segment/*",
            "oducustomer/static/src/studio/*",
            "oducustomer/static/src/broadcast/*",
            "oducustomer/static/src/performance/*",
            "oducustomer/static/src/tracking_queue/*",
            "oducustomer/static/src/trace/*",
            "oducustomer/static/src/people/*",
            "oducustomer/static/src/signup/*",
            "oducustomer/static/src/workflow/*",
        ]
    },
    "application": True,
}
