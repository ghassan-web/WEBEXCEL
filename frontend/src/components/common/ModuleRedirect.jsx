import { useEffect } from "react";
import { redirectToModule } from "../../utils/moduleNavigation";
import IndoreLoader from "./IndoreLoader";

export default function ModuleRedirect() {
  useEffect(() => {
    redirectToModule();
  }, []);

  return <IndoreLoader fullScreen message="Kembali ke portal utama..." />;
}
