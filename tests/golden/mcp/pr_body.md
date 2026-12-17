# Payments v2

We replace the merged PaymentMethod object with a oneOf of CardPayment,
BankTransfer and DigitalWallet, so that card and bank fields can no longer
be sent together.

Payment.status is renamed to Payment.state to match the event stream.
