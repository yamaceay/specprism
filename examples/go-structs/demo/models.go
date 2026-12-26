// Package demo holds the Go structs the reader example reads. It mirrors
// the Payment shape used by the OpenAPI examples so the two trees can be
// compared by hand.
package demo

import "time"

type Payment struct {
  ID        string    `json:"id"`
  Amount    int64     `json:"amount"`
  Currency  string    `json:"currency"`
  Note      string    `json:"note,omitempty"`
  Settled   bool      `json:"settled"`
  CreatedAt time.Time `json:"created_at"`
}

type Refund struct {
  PaymentID string `json:"payment_id"`
  Amount    int64  `json:"amount"`
  Reason    string `json:"reason,omitempty"`
}
