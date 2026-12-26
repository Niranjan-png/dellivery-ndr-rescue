import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { session } from "./api.js";
import Chat from "./Chat.jsx";
import Console from "./Console.jsx";
import Login from "./Login.jsx";
import "./style.css";

function Ops() {
  const [signedIn, setSignedIn] = useState(!!session.get());
  const change = (token) => { session.set(token); setSignedIn(!!token); };
  return signedIn ? <Console onSignOut={() => change(null)} /> : <Login onSignIn={change} />;
}

const chat = location.pathname.match(/^\/chat\/([\w-]+)$/);
createRoot(document.getElementById("root")).render(chat ? <Chat id={chat[1]} /> : <Ops />);
