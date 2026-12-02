import ledger
import summary

ledger.write()
print("Total: %.2f" % summary.total())
