function edit(card: {id: number, amount: number, version: number}) {
  return fetch('/exhibit/edit', {method: 'PUT', body: JSON.stringify({id: card.id, amount: card.amount, version: card.version})})
}
