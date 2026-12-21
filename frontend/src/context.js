import { createContext, useContext } from "react";
export const AdminContext = createContext({ admin: null, admins: [], notify: () => {} });
export const useAdmin = () => useContext(AdminContext);