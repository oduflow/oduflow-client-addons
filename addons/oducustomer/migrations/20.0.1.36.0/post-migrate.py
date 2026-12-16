def migrate(cr, version):
    # Before this version a collection always used Next, even if a draft had
    # previously been a branching Query Objects step and retained its flag.
    cr.execute("UPDATE oducustomer_step SET query_branch = FALSE WHERE kind = 'collection' AND query_branch")
