# First contract

Proposed authenticated POST /embed accepts `{"texts":["Explain TCP three-way handshake"]}`. Return a JSON object containing embeddings, one array of 384 finite numbers per input in order, and dimensions equal to 384. The offline checker expects one input. Reject empty requests and cap batch size before calling the model.
